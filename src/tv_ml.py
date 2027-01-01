"""Read-only forecast archive, numerical attribution and cohort-specific evaluation."""

from collections import Counter
from functools import lru_cache
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pandas_market_calendars as mcal
import plotly.express as px
from scipy.special import expit, logit
from sklearn.metrics import roc_auc_score, roc_curve
import streamlit as st

from .experiments import digest
from .providers.base_provider import fresh, now, stamp, Unavailable
from .research_forecast import ROOT, prices
from .session_signals import confirmed
from .shadow import load_version
from .validation import interval
from .tv_signals import pct as _pct

ET = "America/New_York"
DAILY = "Target session open-to-close direction"
INTRA = "Current session close versus regular open"
MODEL = ROOT / "models/spy_intraday_model.json"
MANAGED = Path.home() / "Library/Application Support/OptionsSignal"
ERRORS = (
    OSError,
    KeyError,
    ValueError,
    IndexError,
    TypeError,
    AttributeError,
    Unavailable,
    RuntimeError,
    EOFError,
    OverflowError,
)


@lru_cache(maxsize=4096)
def _cached(path, mtime, size):
    obj = json.loads(path.read_text())
    if not isinstance(obj, dict):
        raise ValueError("Invalid archive object")
    return obj


def _read(path):
    stat = path.stat()
    return _cached(path, stat.st_mtime_ns, stat.st_size)


@lru_cache(maxsize=24)
def _sessions(year):
    return mcal.get_calendar("NYSE").schedule(f"{year}-01-01", f"{year}-12-31")


@lru_cache(maxsize=32)
def _snapshot(path, mtime, size, provider):
    # Retain only the daily price inputs, never the full multi-provider response.
    return [
        r
        for r in json.loads(path.read_text())["rows"]
        if r.get("kind") == "equity"
        and r.get("provider") == provider
        and r.get("symbol") == "SPY"
        and r.get("precision") == "session"
    ]


def _inputs(root, r):
    name = r["snapshot"]
    if not name.isalnum():
        raise ValueError("Invalid snapshot identifier")
    path = root / "snapshots" / (name + ".json")
    stat = path.stat()
    return _snapshot(path, stat.st_mtime_ns, stat.st_size, r["provider"])


def _intraday(r):
    meta = _read(MODEL)
    if (
        r["model_version"] != digest(MODEL)
        or r["target_date"] <= meta["trained_through"]
    ):
        raise ValueError("Intraday model mismatch")
    minutes = (stamp(r["target_close_utc"]) - stamp(r["bar_end"])).total_seconds() / 60
    if minutes != r["minutes_left"] or min(r["price"], r["opening_sample"]) <= 0:
        raise ValueError("Invalid intraday inputs")
    signal = (
        100 * np.log(r["price"] / r["opening_sample"]) / np.sqrt(max(minutes, 5) / 390)
    )
    effect = float(meta["coefficient"] * signal)
    final = float(expit(np.clip(meta["intercept"] + effect, -35, 35)))
    if not np.isclose(final, r["probability_up"], atol=1e-12, rtol=0):
        raise ValueError("Intraday probability mismatch")
    return dict(
        intercept=meta["intercept"],
        probability=final,
        raw_probability=final,
        inputs={"price_signal_v1": float(signal)},
        standardized={},
        coefficients={"price_signal_v1": meta["coefficient"]},
        effects={"price_signal_v1": effect},
        calibration="No additional calibration. The price signal already incorporates time remaining.",
    )


@lru_cache(maxsize=2048)
def _receipt(path, mtime, size, forecast, session_day):
    raw = json.loads(path.read_text())
    r = json.loads(forecast)
    for key in (
        "forecast_id",
        "model_version",
        "probability_up",
        "issued_at_utc",
        "cutoff",
        "bar_end",
        "price",
        "opening_sample",
    ):
        if raw["forecast"][key] != r[key]:
            raise ValueError("Receipt mismatch")
    rows = raw["rows"]
    slot = confirmed(
        rows, _sessions(session_day.year).loc[session_day], stamp(r["cutoff"])
    )
    if (
        slot != stamp(r["bar_end"])
        or rows[-1]["values"]["close"] != r["price"]
        or rows[0]["values"]["close"] != r["opening_sample"]
    ):
        raise ValueError("Price or bar mismatch")
    return rows[0]["values"]["open"]


def _label(root, folder, path, r, as_of):
    try:
        if stamp(r["target_close_utc"]) > as_of:
            return None
        item = _read(root / folder / path)
        close = stamp(r["target_close_utc"])
        if folder == "outcomes":
            obs = item["observation"]
            if (
                item["date"] != r["target_date"]
                or item["model"] != r["model_sha256"]
                or item["probability"] != r["probability_up"]
                or obs["symbol"] != "SPY"
                or obs["provider"] != r["provider"]
                or stamp(obs["observed"]) != close
                or not fresh(obs, as_of)
                or item["actual"] != int(obs["values"]["close"] > obs["values"]["open"])
            ):
                return None
        else:
            if (
                item["forecast_id"] != r["forecast_id"]
                or not close <= stamp(item["available"]) <= as_of
            ):
                return None
            if folder == "shadow_outcomes" and (
                stamp(item["observed_at"]) != close
                or item["eligible"] != r["prospective_eligible"]
            ):
                return None
        r["outcome_available"] = obs["available"] if folder=="outcomes" else item["available"]
        value = item["final_up" if folder == "intraday_outcomes" else "actual"]
        return value if type(value) is int and value in (0, 1) else None
    except ERRORS:
        return None


def _record(root, folder, path, as_of):
    r = _read(path).copy()
    prior = folder == "forecasts"
    intra = folder == "intraday"
    attempt = folder == "abstentions"
    if attempt:
        r.update(
            forecast_id=f"abstain-{path.parent.name}-{path.stem}",
            model="Daily candidate",
            model_version=path.parent.name,
            experiment_id=path.parent.name,
            issued_at_utc=r["cutoff"],
            timestamp_basis="Decision cutoff only",
            probability_up=None,
            probability_down_or_flat=None,
            baseline_probability=None,
            abstained=True,
            horizon=DAILY,
            data_quality=r.get("reason", "Unavailable"),
            eligibility_notes=[r.get("reason", "Abstention")],
            status="Abstention",
        )
    issued = stamp(r["issued_at_utc"])
    if issued > as_of:
        return None
    day = pd.Timestamp(r["target_date"])
    r.update(scope="Intraday" if intra else "Daily", outcome=None, eligible=False)
    for key, default in dict(
        regimes=[],
        patterns=[],
        price=None,
        contributions_log_odds={},
        eligibility_notes=[],
        abstained=False,
    ).items():
        r.setdefault(key, default)
    if attempt:
        return r
    if prior:
        r.setdefault(
            "forecast_id", "prior-" + r["model_sha256"] + "-" + r["target_date"]
        )
        r.setdefault("baseline_probability", r["probability_up"])
    if not intra:
        r.setdefault("model_version", r["model_sha256"])
    p = r["probability_up"]
    if (
        not r["forecast_id"]
        or type(p) not in (float, int)
        or not 0 <= p <= 1
        or not 0 <= r["probability_down_or_flat"] <= 1
        or abs(1 - p - r["probability_down_or_flat"]) > 1e-12
    ):
        raise ValueError("Invalid forecast")
    cutoff = stamp(r["cutoff"])
    opened, closed = _sessions(day.year).loc[day, ["market_open", "market_close"]]
    if (
        cutoff > issued
        or stamp(r["target_open_utc"]) != opened
        or stamp(r["target_close_utc"]) != closed
        or r["horizon"] != (INTRA if intra else DAILY)
    ):
        raise ValueError("Invalid forecast clock or target")
    if intra:
        slot = stamp(r["bar_end"])
        if not (
            opened < slot <= cutoff <= issued < min(closed, slot + pd.Timedelta("5min"))
        ):
            raise ValueError("Invalid slot")
        try:
            r["contributions_log_odds"] = _intraday(r)["effects"]
            receipt = root / "bar_receipts" / path.parent.name / path.name
            stat = receipt.stat()
            r["reference_open"] = _receipt(
                receipt, stat.st_mtime_ns, stat.st_size, json.dumps(r), day
            )
            r["eligible"] = (
                not r["abstained"] and r.get("prospective_eligible", True) is True
            )
        except ERRORS:
            r["eligibility_notes"] = [
                "Missing or inconsistent intraday model or bar receipt"
            ]
    else:
        input_close = stamp(r["input_session_close_utc"])
        if not input_close <= cutoff <= issued < opened:
            raise ValueError("Daily issuance outside forecast window")
        r["eligible"] = r["prospective_eligible"] is True and not r["abstained"]
        try:
            (source,) = [
                row
                for row in _inputs(root, r)
                if stamp(row["observed"]) == input_close and fresh(row, cutoff)
            ]
            r["price"] = source["values"]["close"]
            r["input_available"] = source["available"]
        except ERRORS:
            r["eligible"] = False
            r["eligibility_notes"] = [
                *r["eligibility_notes"],
                "Source snapshot unavailable",
            ]
        if prior and r.get("model_is_constant_prior"):
            try:
                reconstruct(root, r)
            except ERRORS:
                r["eligible"] = False
                r["eligibility_notes"] = [*r["eligibility_notes"], "Archived benchmark artifact unverified"]
        if not prior:
            if path.parent.name != r["experiment_id"] or path.stem != r["target_date"]:
                raise ValueError("Shadow record path mismatch")
            if r["eligible"]:
                try:
                    registration = _read(
                        _trusted_registry(root)
                        / r["experiment_id"]
                        / "registration.json"
                    )
                    if registration["experiment_id"] != r[
                        "experiment_id"
                    ] or input_close <= stamp(registration["selected_at"]):
                        raise ValueError("Registration follows input")
                except ERRORS:
                    r["eligible"] = False
                    r["eligibility_notes"] = [
                        *r["eligibility_notes"],
                        "No verified registration before input close",
                    ]
            r["patterns"] = [
                k.removeprefix("pattern_")
                for k in ("pattern_bull_flag", "pattern_range_breakout")
                if r.get("standardized_inputs", {}).get(k, 0) > 0
            ]
    outdir = {
        "intraday": "intraday_outcomes",
        "forecasts": "outcomes",
        "shadow": "shadow_outcomes",
    }[folder]
    r["outcome"] = _label(root, outdir, path.relative_to(root / folder), r, as_of)
    return r


def records(root, as_of=None):
    """Only show forecasts after issuance, and outcomes after recorded availability."""
    root = Path(root)
    until = now() if as_of is None else stamp(as_of)
    rows = []
    for folder in ("forecasts", "shadow", "intraday", "abstentions"):
        for path in sorted(
            (root / folder).glob("*.json" if folder == "forecasts" else "*/*.json")
        ):
            try:
                record = _record(root, folder, path, until)
                if record:
                    rows.append(record)
            except ERRORS:
                continue
    counts = Counter(r["forecast_id"] for r in rows)
    return sorted(
        [r for r in rows if counts[r["forecast_id"]] == 1],
        key=lambda r: stamp(r["issued_at_utc"]),
    )


def _trusted_registry(root):
    base = Path(root).resolve().parent.parent
    if base not in (ROOT.resolve(), MANAGED.resolve()):
        raise ValueError("Not a trusted local registry")
    directory = base / "runs/shadow"
    if directory.resolve() != directory:
        raise ValueError("Unexpected model location")
    return directory


def reconstruct(root, record):
    """Independently combine saved coefficients and point-in-time features."""
    from .inference import inference_frame
    from .optimize import predict_bundle

    r = record
    if r.get("abstained"):
        raise ValueError("Abstention has no probability")
    if r["scope"] == "Intraday":
        return _intraday(r)
    if r.get("model_is_constant_prior"):
        prob = _read(ROOT / "models/spy_daily_prior.json")["probability_model"][
            "constant"
        ]
        if (
            prob != r["probability_up"]
            or digest(ROOT / "models/spy_daily_prior.json") != r["model_sha256"]
        ):
            raise ValueError("Archived prior differs from published version")
        return dict(
            probability=prob,
            raw_probability=prob,
            intercept=None,
            inputs={},
            coefficients={},
            standardized={},
            effects={},
            calibration="Frozen historical frequency",
        )
    registry = _trusted_registry(root)
    version = r["experiment_id"]
    if len(version) != 32 or any(c not in "0123456789abcdef" for c in version):
        raise ValueError("Invalid experiment")
    if (
        registry / version / "candidate.joblib"
    ).resolve() != registry / version / "candidate.joblib":
        raise ValueError("Unexpected model artifact path")
    bundle, meta = load_version(version, registry)
    if (
        meta["artifact_sha256"] != r["model_sha256"]
        or meta["model_version"] != r["model"]
    ):
        raise ValueError("Artifact does not match archived forecast")
    cutoff = stamp(r["cutoff"])
    bars = prices(_inputs(Path(root), r), cutoff)
    if bars.index[-1] != pd.Timestamp(r["feature_date"]):
        raise ValueError("Input date mismatch")
    X = inference_frame(bars, bundle, cutoff).tail(1)
    model = bundle["probability_model"]
    if list(X) != model["features"] or list(X) != meta["features"]:
        raise ValueError("Feature order mismatch")
    identity = {
        k: float(bars.iloc[-1][k]) for k in ("open", "high", "low", "close", "volume")
    }
    identity.update(X.iloc[0].to_dict())
    if (
        hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        != r["input_sha256"]
    ):
        raise ValueError("Input fingerprint differs from original")
    scaler, logistic = model["estimator"]
    z = (X.to_numpy()[0] - scaler.mean_) / scaler.scale_
    effects = z * logistic.coef_[0]
    intercept = float(logistic.intercept_[0])
    raw = float(np.clip(expit(intercept + effects.sum()), 1e-6, 1 - 1e-6))
    sig = model.get("sigmoid")
    final = (
        raw
        if sig is None
        else float(
            np.clip(expit(sig["slope"] * logit(raw) + sig["intercept"]), 1e-6, 1 - 1e-6)
        )
    )
    for key, values in [
        ("standardized_inputs", z),
        ("contributions_log_odds", effects),
    ]:
        if not np.allclose(values, [r[key][name] for name in X], atol=1e-12, rtol=0):
            raise ValueError("Archived contribution mismatch")
    if not np.allclose(
        [predict_bundle(model, X)[0], r["probability_up"]], final, atol=1e-12, rtol=0
    ):
        raise ValueError("Forecast reconstruction mismatch")
    return dict(
        intercept=intercept,
        raw_probability=raw,
        probability=final,
        inputs=X.iloc[0].to_dict(),
        coefficients=dict(zip(X, logistic.coef_[0])),
        standardized=dict(zip(X, z)),
        effects=dict(zip(X, effects)),
        frozen_at=bundle["specification"]["frozen_at_utc"],
        calibration="No sigmoid fitted" if sig is None else "Fitted sigmoid",
    )


def _eastern(t):
    return stamp(t).tz_convert(ET).strftime("%b %d, %Y · %H:%M:%S %Z")


def explain(root, record):
    r = record
    st.subheader("Why the algorithm made this prediction")
    st.caption(f"{r['model']} · {_eastern(r['issued_at_utc'])} · {r['horizon']}")
    st.caption(f"{r['forecast_id']} · {r['model_version']}")
    if r.get("abstained"):
        st.warning(
            f"Daily attempt at cutoff · {r.get('reason', 'Unavailable')}. No prediction was saved for this attempt."
        )
        return
    p = r["probability_up"]
    b = r.get("baseline_probability")
    for col, label, value in zip(
        st.columns(4),
        ["Up", "Down or flat", "Frozen prior", "Difference"],
        [
            _pct(p),
            _pct(1 - p),
            _pct(b),
            f"{100 * (p - b):+.2f} pp" if b is not None else "—",
        ],
    ):
        col.metric(label, value)
    if not r["eligible"]:
        st.warning(
            "Excluded from scoring · "
            + ", ".join(r["eligibility_notes"] or ["Unverified eligibility"])
        )
    event = r.get("input_session_close_utc") or r["bar_end"]
    age = (stamp(r["issued_at_utc"]) - stamp(event)).total_seconds() / 60
    st.caption(
        f"{r['provider']} · {r.get('data_quality') or 'Quality not recorded'} · Input ended {_eastern(event)} · {age:.1f} minutes before issue"
    )
    with st.expander("Timing and outcome"):
        st.json(
            {
                k: r.get(k)
                for k in (
                    "issued_at_utc",
                    "cutoff",
                    "input_available",
                    "bar_end",
                    "target_open_utc",
                    "target_close_utc",
                    "price",
                    "opening_sample",
                    "minutes_left",
                    "regimes",
                    "validation",
                    "eligible",
                    "outcome",
                    "paper",
                )
            }
        )
    try:
        result = reconstruct(root, r)
    except ERRORS:
        st.warning(
            "The model, recorded inputs or fingerprint could not be verified. Only recorded contributions are shown."
        )
        if r.get("contributions_log_odds"):
            st.dataframe(
                pd.Series(r["contributions_log_odds"], name="Recorded log odds")
            )
        return
    if not result["effects"]:
        st.info("This is the frozen prior. No market feature enters its probability.")
        return
    data = pd.DataFrame(
        {k: result[k] for k in ("inputs", "standardized", "coefficients", "effects")}
    ).rename(
        columns=dict(
            inputs="Raw value",
            standardized="Standardized",
            coefficients="Coefficient",
            effects="Log odds",
        )
    )
    data = (
        data.rename_axis("Feature")
        .reset_index()
        .sort_values("Log odds", key=abs, ascending=False)
    )
    data["Direction"] = np.where(
        data["Log odds"] > 0,
        "Bullish",
        np.where(data["Log odds"] < 0, "Bearish", "Neutral"),
    )
    fig = px.bar(
        data,
        x="Log odds",
        y="Feature",
        color="Direction",
        orientation="h",
        color_discrete_map=dict(
            Bullish="#23c69d", Bearish="#fb7185", Neutral="#94a3b8"
        ),
    )
    fig.update_yaxes(categoryorder="array", categoryarray=data.Feature.tolist()[::-1])
    fig.update_layout(
        height=max(220, len(data) * 30 + 95),
        margin=dict(l=0, r=5, t=0, b=0),
        legend_orientation="h",
    )
    st.plotly_chart(fig, width="stretch", key="effects-" + r["forecast_id"])
    st.caption(
        f"Intercept {result['intercept']:+.8f} · Sum of effects {data['Log odds'].sum():+.8f} · Reconstructed {_pct(result['probability'])} · Calibration change {(result['probability'] - result['raw_probability']) * 100:+.5f} pp"
    )
    st.caption(
        f"{result['calibration']} · All {len(data)} inputs verified · No missing features"
    )
    if r["scope"] == "Daily":
        st.caption(
            f"Model frozen {_eastern(result['frozen_at'])}. Input session ended {_eastern(r['input_session_close_utc'])}."
        )
        st.caption(
            "The frozen model uses standardized inputs. Even an absent flag can shift log odds relative to its training mean. Regime labels, options and other markets are context only."
        )
    else:
        st.caption(
            "The frozen coefficient already incorporates training standardization. The input scales the move since the first five-minute close by time remaining. No matched prior was saved."
        )
    st.dataframe(data, hide_index=True, width="stretch", height="content")


def _select(root, key):
    rows = records(root)
    if not rows:
        st.info("No recorded forecasts are available.")
        return [], None
    scopes = list(dict.fromkeys(r["scope"] for r in rows))
    scope = st.radio("Forecast horizon", scopes, horizontal=True, key=key + "scope")
    history = [r for r in rows if r["scope"] == scope]
    versions = list(dict.fromkeys(r["model_version"] for r in reversed(history)))
    version = st.selectbox(
        "Version",
        versions,
        format_func=lambda v: (
            next(r["model"] for r in history if r["model_version"] == v)
            + " · "
            + v[:10]
        ),
        key=key + "version",
    )
    subset = [r for r in reversed(history) if r["model_version"] == version]
    selected = st.selectbox(
        "Issued in Eastern time",
        range(len(subset)),
        format_func=lambda i: (
            f"{_eastern(subset[i]['issued_at_utc'])} · {_pct(subset[i]['probability_up'])} · {subset[i]['target_date']}"
        ),
        key=key + "record",
    )
    return history, subset[selected]


def render_forecasts(root):
    history, selected = _select(root, "archive")
    if not selected:
        return
    table = pd.DataFrame(
        [
            dict(
                Issued=_eastern(r["issued_at_utc"]),
                Target=r["target_date"],
                Model=r["model"],
                Version=r["model_version"][:10],
                Up=_pct(r["probability_up"]),
                Prior=_pct(r.get("baseline_probability")),
                Outcome={None: "—", 1: "Up", 0: "Down or flat"}[r["outcome"]],
                Eligible=r["eligible"],
                Note=" · ".join(r["eligibility_notes"]),
                ID=r["forecast_id"],
                UTC=r["issued_at_utc"],
            )
            for r in reversed(history)
        ]
    )
    st.dataframe(
        table, hide_index=True, width="stretch", height=min(440, 38 * len(table) + 45)
    )
    st.download_button(
        "Export forecast records",
        table.to_csv(index=False),
        "forecast-history.csv",
        "text/csv",
    )
    matched = [
        r
        for r in history
        if r["target_date"] == selected["target_date"]
        and r["horizon"] == selected["horizon"]
        and r.get("bar_end") == selected.get("bar_end")
        and not r["abstained"]
    ]
    if len(matched) > 1:
        st.markdown("**Same target session · separate issue times**")
        for col, r in zip(st.columns(len(matched)), matched):
            col.metric(r["model"], _pct(r["probability_up"]))
            col.caption(
                _eastern(r["issued_at_utc"])
                + " · "
                + ("Eligible" if r["eligible"] else "Excluded")
            )
    explain(root, selected)


def render_features(root):
    history, r = _select(root, "features")
    if not r:
        return
    explain(root, r)
    effects = [
        dict(Issued=_eastern(x["issued_at_utc"]), **x["contributions_log_odds"])
        for x in history
        if x["model_version"] == r["model_version"]
        and x["contributions_log_odds"]
        and stamp(x["issued_at_utc"]) <= stamp(r["issued_at_utc"])
    ]
    if len(effects) >= 2:
        st.markdown("**Contribution history · same frozen version**")
        table = pd.DataFrame(effects).set_index("Issued")
        choice = st.multiselect(
            "Features",
            list(table),
            default=table.abs().mean().nlargest(4).index.tolist(),
        )
        if choice:
            st.scatter_chart(table[choice], y_label="Log odds")
            st.dataframe(
                table[choice]
                .abs()
                .rank(axis=1, ascending=False, method="min")
                .rename_axis("Absolute effect rank by issue")
            )


def scores(view):
    """One vote per target session, distributed uniformly over its eligible issues."""
    y = view.actual.to_numpy(dtype=int)
    p = view.probability.to_numpy(dtype=float)
    if not np.isin(y, [0, 1]).all() or not ((p >= 0) & (p <= 1)).all():
        raise ValueError("Invalid probabilities or outcomes")
    w = 1 / view.groupby("date").date.transform("size").to_numpy()
    w /= w.sum()
    hit = y == (p >= 0.5)
    loss = -np.log(np.maximum(np.where(y, p, 1 - p), np.finfo(float).eps))
    balanced = auc = None
    if len(np.unique(y)) == 2:
        balanced = float(
            np.mean([np.average(hit[y == v], weights=w[y == v]) for v in (0, 1)])
        )
        auc = roc_auc_score(y, p, sample_weight=w)
    return dict(
        sessions=view.date.nunique(),
        issues=len(y),
        accuracy=w @ hit,
        balanced_accuracy=balanced,
        roc_auc=auc,
        log_loss=w @ loss,
        brier=w @ ((p - y) ** 2),
    )


def _cohort(rows):
    return pd.DataFrame(
        [
            dict(
                date=r["target_date"],
                issue=r.get("bar_end", r["target_date"]),
                model=r["model"] + " · " + r["model_version"][:12],
                actual=r["outcome"],
                probability=r["probability_up"],
                prior=r.get("baseline_probability"),
                expanding=r.get("expanding_probability"),
                sign_open=float(r["price"] > r["reference_open"])
                if r.get("reference_open")
                else None,
                hour=stamp(r["issued_at_utc"]).tz_convert(ET).strftime("%H:00"),
                regime=" · ".join(r["regimes"]) or "Unrecorded",
                pattern=r.get("patterns") or ["No recorded detection"],
            )
            for r in rows
            if r["eligible"] and r["outcome"] is not None and not r["abstained"]
        ]
    )


def match(table, versions):
    subset = table[table.model.isin(versions)].copy()
    if subset.duplicated(["model", "date", "issue"]).any():
        raise ValueError("Repeated prediction in matched panel")
    groups = subset.groupby(["date", "issue"])
    return subset[
        (groups.model.transform("size") == len(versions))
        & (groups.actual.transform("nunique") == 1)
    ]


def _summary(view, window, intra):
    p = view.probability.to_numpy()
    y = view.actual.to_numpy()
    data = view.assign(hit=(p >= 0.5) == y)
    daily = data.groupby("date").hit.mean().to_frame("Model")
    results = scores(view)
    for col, key, name in zip(
        st.columns(4),
        ["sessions", "issues", "accuracy", "brier"],
        ["Sessions", "Predictions", "Accuracy", "Brier score"],
    ):
        value = results[key]
        col.metric(
            name,
            _pct(value)
            if key == "accuracy"
            else str(value)
            if key in ("issues", "sessions")
            else f"{value:.4f}",
        )
    if "prior" in view:
        for field, name in [
            ("prior", "Frozen prior"),
            ("expanding", "Expanding prior"),
            ("sign_open", "Price above open"),
        ]:
            if view[field].notna().all():
                daily[name] = (
                    view.assign(correct=(view[field] >= 0.5) == y)
                    .groupby("date")
                    .correct.mean()
                )
    st.dataframe(
        daily.mean().rename("Directional accuracy").to_frame().T, hide_index=True
    )
    block = 5 if intra else 21
    if len(daily) >= 2 * block:
        low, high = interval(daily.Model.to_numpy(), block)["ci"]
        st.caption(
            f"95% accuracy interval · {low:.2%} to {high:.2%} · circular blocks of {block} sessions"
        )
    else:
        st.caption(
            f"At least {block * 2} sessions required here for a two-block minimum. Interval unavailable."
        )
    if len(daily) >= window:
        st.line_chart(
            daily.rolling(window).mean().dropna(),
            y_label=f"Accuracy over {window} sessions",
        )
    else:
        st.caption(f"{window}-session rolling accuracy needs more eligible sessions.")
    w = 1 / data.groupby("date").date.transform("size").to_numpy()
    data = data.assign(
        weight=w,
        bin=np.minimum((p * 10).astype(int), 9),
        estimate=w * p,
        observed=w * y,
        direction=np.where(y, "Up", "Down or flat"),
    )
    left, right = st.columns(2)
    with left:
        st.markdown("**Predicted probability by actual direction**")
        st.plotly_chart(
            px.histogram(
                data,
                x="probability",
                y="weight",
                color="direction",
                nbins=20,
                range_x=[0, 1],
                labels={
                    "probability": "P(up)",
                    "direction": "Outcome",
                    "weight": "session weight",
                },
            ),
            width="stretch",
        )
        counts = np.bincount(y.astype(int) * 2 + (p >= 0.5), minlength=4).reshape(2, 2)
        st.markdown("**Confusion matrix · issue counts**")
        st.dataframe(
            pd.DataFrame(
                counts,
                index=["Actual down or flat", "Actual up"],
                columns=["Predicted down or flat", "Predicted up"],
            )
        )
    with right:
        st.markdown("**Calibration by probability decile**")
        bins = data.groupby("bin")[["estimate", "observed", "weight"]].sum()
        bins = bins[["estimate", "observed"]].div(bins.weight, axis=0)
        fig = px.scatter(
            bins,
            x="estimate",
            y="observed",
            range_x=[0, 1],
            range_y=[0, 1],
            labels={"estimate": "Mean P(up)", "observed": "Observed up frequency"},
        )
        fig.add_shape(type="line", x0=0, y0=0, x1=1, y1=1, line_dash="dot")
        st.plotly_chart(fig, width="stretch")
    if len(np.unique(y)) == 2:
        fpr, tpr, _ = roc_curve(y, p, sample_weight=w)
        st.plotly_chart(
            px.line(
                x=fpr,
                y=tpr,
                labels={"x": "False positive rate", "y": "True positive rate"},
                title=f"ROC · AUC {results['roc_auc']:.3f}",
            ),
            width="stretch",
        )
    else:
        st.info(
            "Only one realized class is present. ROC and balanced accuracy are unavailable."
        )
    for field, label in [
        ("hour", "Issue hour · ET"),
        ("regime", "Recorded market regime"),
        ("pattern", "Recorded pattern"),
    ]:
        if field in view:
            st.caption(label)
            st.dataframe(
                pd.DataFrame(
                    [
                        dict(group=g, **scores(chunk))
                        for g, chunk in view.explode(field).groupby(field)
                    ]
                ),
                hide_index=True,
            )


def _historical(root):
    folders = {
        p.parent.name: p
        for base in (ROOT, Path(root).parent.parent)
        for p in (base / "runs/candidates").glob("*/predictions.csv")
    }
    if not folders:
        st.info("No out-of-sample predictions in runs/candidates.")
        return pd.DataFrame()
    run = st.selectbox("Retrospective experiment", sorted(folders))
    path = folders[run]
    if digest(path) != _read(path.parent / "experiment.json")["artifact_sha256"]:
        st.warning("Prediction archive checksum mismatch.")
        return pd.DataFrame()
    table = pd.read_csv(path)
    target = st.radio(
        "Historical target", ["open_to_close", "close_to_close"], horizontal=True
    )
    table = table[table.target == target].copy()
    table["issue"] = table.date
    table["date"] = table.target_date
    table["regime"] = (
        table.trend
        + " · "
        + np.where(table.vol == 1, "high volatility", "low volatility")
    )
    table["expanding"] = table.date.map(
        table[table.model == "A_prior"].set_index("date").probability
    )
    st.caption(
        "Purged walk-forward archive · expanding prior · previously inspected dates · no prospective claims"
    )
    return table.assign(prior=np.nan, sign_open=np.nan)


def _coverage(rows, intra):
    if not rows:
        return
    if intra:
        total = 0
        for day in {pd.Timestamp(r["target_date"]) for r in rows}:
            session = _sessions(day.year).loc[day]
            elapsed = min(
                session.market_close - pd.Timedelta("5min"), now().floor("5min")
            )
            total += max(0, int((elapsed - session.market_open) / pd.Timedelta("5min")))
        valid = sum(r["eligible"] for r in rows)
        st.caption(
            f"{valid} valid shadow issues across {total} expected slots on represented days · {_pct(valid / total if total else None)} coverage · no score for missed slots"
        )
    else:
        attempts = sum(r["abstained"] for r in rows)
        st.caption(
            f"{attempts} abstentions in {len(rows)} recorded candidate attempts ({_pct(attempts / len(rows))}). An attempt can be followed by a successful issue. See System Health for schedule gaps."
        )


def render_performance(root):
    st.caption(
        "Each target session carries equal weight. Accuracy uses a 50% directional cutoff. Trade rules are evaluated separately in Paper Portfolio."
    )
    source = st.radio(
        "Evaluation cohort",
        ["Daily shadow", "Intraday shadow", "Daily prior", "Historical out of sample"],
        horizontal=True,
    )
    intra = source == "Intraday shadow"
    if source == "Historical out of sample":
        panel = _historical(root)
    else:
        rows = [
            r
            for r in records(root)
            if (r["scope"] == "Intraday") == intra
            and bool(r.get("model_is_constant_prior")) == (source == "Daily prior")
        ]
        if source != "Daily prior":
            _coverage(rows, intra)
            if not intra:
                from .operations import coverage

                try:
                    active = coverage(now(), Path(root), _trusted_registry(root))
                    for version, stats in active.items():
                        st.caption(
                            f"Registered candidate {version[:10]} · {stats['eligible']} eligible issues of {stats['expected']} scheduled sessions · {_pct(stats['coverage'])} coverage"
                        )
                except ERRORS:
                    st.caption("Registered session denominator unavailable.")
        excluded = sum(not r["eligible"] and not r["abstained"] for r in rows)
        pending = sum(r["eligible"] and r["outcome"] is None for r in rows)
        st.caption(
            f"{excluded} excluded · {pending} awaiting outcomes or verified settlement"
        )
        if intra:
            st.caption(
                "Current close versus regular open · experimental cross-provider application · receipt-verified diagnostics only. Price above open uses the first bar’s open. No matched prior probability saved."
            )
        panel = _cohort(rows)
    if panel.empty:
        st.info(
            "No eligible settled forecasts for this cohort. Unresolved and pre-freeze records are available in Recorded Forecasts."
        )
        return
    names = sorted(panel.model.unique())
    selected = st.multiselect(
        "Compare on shared sessions and issue slots", names, default=names
    )
    if not selected:
        return
    panel = match(panel, selected)
    if panel.empty:
        st.info("These versions have no common eligible dates and issue slots.")
        return
    metrics = pd.DataFrame(
        [dict(model=name, **scores(chunk)) for name, chunk in panel.groupby("model")]
    )
    st.dataframe(metrics, hide_index=True, width="stretch")
    st.download_button(
        "Export matched metrics",
        metrics.to_csv(index=False),
        "matched-metrics.csv",
        "text/csv",
    )
    choice = st.selectbox("Inspect model", selected)
    window = st.select_slider(
        "Rolling sessions", options=[10, 20, 60, 120, 252], value=20
    )
    _summary(panel[panel.model == choice], window, intra)
