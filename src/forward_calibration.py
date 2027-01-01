"""Frozen close-vs-open diagnostic. Run audit offline only, never fit in Streamlit."""

import hashlib
import json
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import expit
from .train_intraday import load_rows, fit
from .intraday import probability_up

MODEL = Path(__file__).resolve().parents[1] / "models/spy_intraday_model.json"


def digest():
    return hashlib.sha256(MODEL.read_bytes()).hexdigest()


def _artifact(root):
    try:
        data = json.loads(
            (Path(root) / "../../runs/forward/calibration.json").resolve().read_text()
        )
        if isinstance(data, dict) and data.get("digest") == digest():
            return data
    except (OSError, ValueError):
        pass
    return {}


def baseline(root, r, *, audit=None):
    if r.get("scope") != "Intraday":
        return None
    a = _artifact(root) if audit is None else audit
    if (
        a
        and r.get("model_version") == a["digest"]
        and r.get("target_date", "") > a["through"]
    ):
        return a["prior"]
    return None


def fold(train, test):
    if train.day.max() >= test.day.min():
        raise ValueError("Sessions overlap")
    m = fit(train)
    out = test.copy()
    out["Logistic"] = [
        probability_up(m, v.price, v.anchor, v.minutes_left) for v in test.itertuples()
    ]
    out["Prior"] = train.groupby("day").label.first().mean()
    out["Coin"] = 0.5
    # Session-weighted frequency conditioned on direction, with add-one smoothing.
    w = 1 / train.groupby("day").day.transform("size")
    for col, key in [
        ("Open sign", "above"),
        ("Momentum", "momentum"),
        ("Clock", "clock"),
    ]:
        g = (
            pd.DataFrame({"n": w, "positive": train.label * w})
            .groupby(train[key])
            .sum()
        )
        if key == "clock":
            groups = train.groupby(key).label.agg(["sum", "count"])
            estimate = (groups["sum"] + 1) / (groups["count"] + 2)
        else:
            estimate = (g.positive + 1) / (g.n + 2)
        out[col] = test[key].map(estimate).fillna(out.Prior)
    # Conditional random walk with empirical, centered terminal increments by time left.
    pools = {
        k: (x - x.mean()).sort_values().to_numpy()
        for k, x in train.groupby("minutes_left").increment
    }
    out["Random walk"] = [
        (1 + len(pools[t]) - np.searchsorted(pools[t], -gap, side="right"))
        / (2 + len(pools[t]))
        if t in pools
        else 0.5
        for t, gap in zip(test.minutes_left, test.gap)
    ]
    return out


def diagnostics(frame, model):
    p = frame[model].to_numpy()
    if np.any((p <= 0) | (p >= 1)) or not np.isfinite(p).all():
        raise ValueError("Need interior probabilities")
    z = np.log(p) - np.log1p(-p)
    y = frame.label.to_numpy()
    w = 1 / frame.groupby("day").day.transform("size").to_numpy()
    w /= w.sum()
    slope = offset = None
    if np.ptp(z) > 1e-9 and len(np.unique(y)) == 2:
        X = np.column_stack([np.ones(len(y)), z])

        def objective(b):
            v = X @ b
            return w @ (np.logaddexp(0, v) - y * v), X.T @ (w * (expit(v) - y))

        result = minimize(objective, [0.0, 1.0], jac=True, method="BFGS", tol=1e-8)
        if result.success and max(abs(result.x)) < 100:
            offset, slope = map(float, result.x)
    return dict(
        model=model,
        sessions=frame.day.nunique(),
        issues=len(frame),
        log_loss=float(w @ (np.logaddexp(0, z) - z * y)),
        brier=float(w @ ((p - y) ** 2)),
        accuracy=float(w @ ((p >= 0.5) == y)),
        intercept=offset,
        slope=slope,
        mean_probability=float(w @ p),
        observed=float(w @ y),
    )


def audit(history, daily):
    f = load_rows(Path(history), daily)
    model = json.loads(MODEL.read_text())
    days = f.day.unique()
    if (
        len(days) != model["training_sessions"]
        or days[-1] != model["trained_through"]
        or not all(
            np.isclose(model[k], v, rtol=0, atol=1e-10) for k, v in fit(f).items()
        )
    ):
        raise ValueError("Frozen model not reproduced")
    daily = pd.read_csv(daily, index_col="date")
    f["gap"] = np.log(f.price / f.day.map(daily.open))
    f["increment"] = np.log(f.day.map(daily.close) / f.price)
    f["above"] = f.gap > 0
    f["momentum"] = np.sign(f.groupby("day").price.diff().fillna(0))
    clock = pd.to_datetime(f.as_of, utc=True).dt.tz_convert("America/New_York")
    f["clock"] = clock.dt.strftime("%H:%M")
    f["hour"] = clock.dt.strftime("%H")
    oos = pd.concat(
        [
            fold(f[f.day < days[i]], f[f.day.isin(days[i : i + 5])])
            for i in range(len(days) * 3 // 4, len(days), 5)
        ]
    )
    buckets = pd.cut(
        oos.Logistic,
        [
            0,
            0.002,
            0.01,
            0.05,
            0.1,
            0.2,
            0.3,
            0.4,
            0.5,
            0.6,
            0.7,
            0.8,
            0.9,
            0.95,
            0.99,
            0.998,
            1,
        ],
        include_lowest=True,
    )
    models = [
        diagnostics(oos, k)
        for k in (
            "Logistic",
            "Prior",
            "Clock",
            "Momentum",
            "Open sign",
            "Random walk",
            "Coin",
        )
    ]
    if abs(models[0]["log_loss"] - model["validation"]["intraday"]["log_loss"]) > 1e-9:
        raise ValueError("Changed evaluation")
    return dict(
        prior=float(f.groupby("day").label.first().mean()),
        through=days[-1],
        digest=digest(),
        models=models,
        buckets=[
            dict(bucket=str(k), **diagnostics(g, "Logistic"))
            for k, g in oos.groupby(buckets, observed=True)
        ],
        hours=[
            dict(hour=k, **diagnostics(g, "Logistic")) for k, g in oos.groupby("hour")
        ],
    )


def render(root):
    import streamlit as st
    import plotly.express as px

    st.subheader("Close versus open · calibration")
    a = _artifact(root)
    if not a:
        st.info("No matching historical calibration audit installed.")
        return
    st.caption(
        "Historical expanding windows · 25 test sessions, five at a time. Each session has equal weight within each table row. Probability is for finishing above the regular open. The first five-minute close anchors the feature. No adjustment applied."
    )
    st.dataframe(a["models"], hide_index=True, width="stretch")
    df = pd.DataFrame(a["buckets"])
    fig = px.scatter(
        df,
        x="mean_probability",
        y="observed",
        size="sessions",
        hover_data=["bucket", "issues"],
        range_x=[0, 1],
        range_y=[0, 1],
        labels={"mean_probability": "Mean forecast", "observed": "Observed up rate"},
    )
    fig.add_shape(type="line", x0=0, x1=1, y0=0, y1=1, line_dash="dash")
    st.plotly_chart(fig, width="stretch")
    st.caption(
        "Points represent occupied probability buckets. Multiple issues can share one outcome. Sparse tails and separated samples do not support reliable calibration estimates."
    )
    st.dataframe(df, hide_index=True, width="stretch")
    st.write("By hour of issue · Eastern")
    st.dataframe(a["hours"], hide_index=True, width="stretch")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("history", "daily", "output"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    data = audit(args.history, args.daily)
    with args.output.open("x") as stream:
        json.dump(data, stream, allow_nan=False, indent=2)
