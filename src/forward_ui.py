"""Forward study controls and views. Reads saved issues only."""

import json
from pathlib import Path
import pandas as pd
import streamlit as st
from .forward_signals import HORIZONS, transitions, Config, event
from .forward_archive import artifacts, records
from .forward_features import build, regime, evidence, regime_table
from .providers.base_provider import stamp
from .tv_data import ET, bars, epoch
from .tv_signals import issue, pct

LABELS = {
    "benchmark": "Benchmark · close vs open",
    "daily": "Daily · original models",
    **HORIZONS,
}


@st.cache_data(show_spinner=False, max_entries=4)
def studies(f):
    return build(f)


def local(t):
    return stamp(t).tz_convert(ET).strftime("%b %d %H:%M:%S") if t else "—"


def controls(available=()):
    a, b, c = st.columns([2, 2, 1.4], vertical_alignment="bottom")
    horizon = a.selectbox(
        "Prediction horizon",
        list(LABELS),
        key="spy_prediction_horizon",
        format_func=lambda h: LABELS[h] + (" · active issue" if h in available else ""),
    )
    mode = b.selectbox("Selection", ["Follow latest", "Inspect historical forecast"])
    with c.popover("Layers", use_container_width=True):
        all_rows = st.checkbox("Every recorded forecast and signal", False)
        st.caption(
            "Visibility settings affect markers only. Research signals and paper fills are independent."
        )
        flags = {
            label: st.checkbox(label, default)
            for label, default in [
                ("Equity signals", True),
                ("Options buys", True),
                ("Options sells", True),
                ("Option spreads", True),
                ("ML forecasts", True),
                ("Technical indicators", True),
                ("Chart patterns", True),
                ("Options signals", True),
                ("Historical outcomes", False),
                ("Ineligible opportunities", False),
                ("Regime background", False),
                ("Support and resistance zones", False),
            ]
        }
        st.caption("Experimental transition controls")
        confidence = st.slider("Minimum directional confidence (%)", 50, 99, 55)
        persistence = st.number_input("Consecutive forecasts", 1, 10, 1)
        cooldown = st.number_input("Cooldown (minutes)", 0, 180, 0)
        hysteresis = st.slider("Hysteresis (percentage points)", 0, 15, 2)
        expiry = st.number_input("Expire after (minutes)", 5, 390, 15)
    return (
        horizon,
        mode,
        all_rows,
        flags,
        Config(confidence / 100, persistence, cooldown, hysteresis / 100, expiry),
    )


def context(root, clock, horizon, forward=None):
    from .tv_ml import records as original

    if forward is None:
        forward = records(root, clock)
    if any(
        not 0 <= r["probability_up"] <= 1 or not 0 <= r["baseline_probability"] <= 1
        for r in forward
    ):
        raise ValueError("Invalid archived forward probability")
    if horizon in HORIZONS:
        return forward, [r for r in forward if r["horizon"] == horizon]
    rows = [
        r
        for r in original(root, as_of=clock)
        if r["scope"] == ("Intraday" if horizon == "benchmark" else "Daily")
    ]
    if horizon == "benchmark":
        from .forward_calibration import baseline, _artifact

        audit = _artifact(root)

        for r in rows:
            if r.get("baseline_probability") is None:
                r["baseline_probability"] = baseline(root, r, audit=audit)
    return forward, rows


def matrix(rows, as_of):
    st.subheader("Multi-Horizon Prediction Matrix")
    data = []
    for h, name in HORIZONS.items():
        row = next(
            (r for r in reversed(rows) if r["horizon"] == h and issue(r) <= as_of), None
        )
        if not row:
            data.append(
                dict(
                    Horizon=name,
                    Status="Awaiting first issue",
                    Validation="Experimental",
                )
            )
            continue
        p = row["probability_up"]
        b = row["baseline_probability"]
        age = as_of - stamp(row["bar_end"])
        data.append(
            dict(
                Horizon=name,
                Up=pct(p),
                Down_or_flat=pct(1 - p),
                Target_ET=local(row["target_end_utc"]),
                Trained_through=local(row["training_cutoff_utc"]),
                Expected=pct(row.get("expected_return")),
                Baseline=pct(b),
                Difference=f"{100 * (p - b):+.2f} pp",
                Issued_ET=local(row["issued_at_utc"]),
                Regime=row["regime"],
                Status=(
                    "Settled"
                    if row.get("outcome_available")
                    and stamp(row["outcome_available"]) <= as_of
                    else "Awaiting outcome"
                    if stamp(row["target_end_utc"]) <= as_of
                    else "Older issue"
                    if age >= pd.Timedelta("5min") and h != "next"
                    else "Shadow"
                ),
                Validation="Experimental",
                Age=f"{age.total_seconds() / 60:.1f} min",
                Version=row["model_version"][:10],
            )
        )
    st.dataframe(data, hide_index=True, width="stretch")
    st.caption(
        "Latest stored issue per horizon at the selected time. Expected returns are gross estimates. These candidates have no promotion approval. Five-session forecast unavailable. No validated uncertainty bands."
    )


def annotate(payload, rows, all_rows, flags, cfg, low, high, source, markers):
    allowed = transitions(source, cfg, low, high)
    if not all_rows:
        ids = {r["forecast_id"] for r in rows}
        payload["events"] = [
            e for e in payload["events"] if e["id"] not in ids or e["id"] in allowed
        ]
    if not flags.get("Chart patterns", flags.get("Technical signals", True)):
        payload["events"] = [e for e in payload["events"] if e["kind"] != "pattern"]
        payload["zones"] = []
    if flags.get("Support and resistance zones"):
        candles = payload["candles"]
        for i in range(40, len(candles) - 1):
            window = candles[i - 40 : i]
            high = max(x["high"] for x in window)
            low = min(x["low"] for x in window)
            a, b = candles[i : i + 2]
            if b["time"] - a["time"] > 14400:
                continue
            for price, color in ((low, "#46dbb8"), (high, "#ff7885")):
                width = 0.04 * (high - low)
                payload["zones"].append(
                    dict(
                        start=a["time"],
                        end=b["time"],
                        high=price + width,
                        low=price - width,
                        color=color,
                        label="",
                    )
                )
    prior = {}
    details = {}
    for r in rows:
        if (
            flags["Historical outcomes"]
            and r.get("outcome") is not None
            and r.get("probability_up") is not None
        ):
            t = r.get("outcome_available")
            if t:
                ok = int(r["probability_up"] >= 0.5) == r["outcome"]
                payload["events"].append(
                    dict(
                        id="result:" + r["forecast_id"],
                        time=stamp(t).timestamp(),
                        kind="correct" if ok else "incorrect",
                        name="Correct" if ok else "Incorrect",
                        detail=r["forecast_id"]
                        + " · At 50% boundary · label available "
                        + t,
                    )
                )
        if r.get("scope") != "Forward":
            continue
        decisions = [r["decision"], *r.get("options", [])]
        for i, d in enumerate(decisions):
            key = (r["target_date"], i)
            state = (d["signal"], d["status"], d["generated"])
            change = prior.get(key) != state
            prior[key] = state
            if not (change or all_rows):
                continue
            layer = (
                "Equity signals"
                if i == 0
                else "Option spreads"
                if "SPREAD" in d["signal"]
                else "Options sells"
                if d["signal"].startswith("SELL")
                else "Options buys"
            )
            if not flags[layer] or (i and not flags.get("Options signals", True)):
                continue
            if not d["generated"] and not flags["Ineligible opportunities"]:
                continue
            e = event(r, d)
            if not d["generated"]:
                e.update(
                    kind="abstain" if d["signal"] == "ABSTAIN" else "wait",
                    name="Withheld · " + d["signal"],
                )
            payload["events"].append(e)
            details[e["id"]] = (r, d)
    return details


def bands(payload, features):
    labels = regime_table(features)
    colors = {
        "Bullish trending": "#36d8b117",
        "Bearish trending": "#ff788517",
        "Sideways": "#a6b9d20d",
    }
    from .tv_data import epoch

    selected = {epoch(t): name for t, name in labels.trend.items()}
    blocks = []
    for a, b in zip(payload["candles"], payload["candles"][1:]):
        color = colors.get(selected.get(a["time"]))
        if color and b["time"] - a["time"] == 300:
            blocks.append(dict(start=a["time"], end=b["time"], color=color))
    payload["regimeBands"] = blocks


def decision_table(row, horizon, as_of):
    from .forward_options import PLANS

    active = (
        row
        and row.get("scope") == "Forward"
        and row.get("horizon") == horizon
        and issue(row) <= as_of
    )
    if not active:
        row = {}
    reason = (
        "Select a forward horizon"
        if horizon not in HORIZONS
        else "No saved issue in view"
    )
    d = row.get("decision", {})
    options = {item["signal"]: item for item in row.get("options", [])}
    data = []
    for name in ("BUY_SPY", "SELL_SPY", "HOLD", "EXIT", *PLANS):
        if name in PLANS:
            item = options.get(name)
        elif name == "BUY_SPY" or name == d.get("signal"):
            item = d
        else:
            item = {
                "status": "Ineligible",
                "reason": "No open SPY position in flat trial",
            }
        if not active:
            item = {"status": "Unavailable", "reason": reason}
        elif not item:
            item = {"status": "Unavailable", "reason": "Decision missing from archive"}
        signal = item.get("signal", "—") if item.get("generated") or item is d else "—"
        data.append(
            {
                "Strategy": name.replace("_", " ").title().replace("Spy", "SPY"),
                "Eligibility": item["status"].replace(
                    "Research signal generated", "Eligible"
                ),
                "Signal": signal.replace("_", " "),
                "Reason": item["reason"],
            }
        )
    return data


def intelligence(root, row, features, horizon, as_of):
    from .forward_options import render_options

    active = row if row and horizon in HORIZONS else None
    options = active.get("options", []) if active else []
    st.markdown("**Strategy decisions**")
    if active:
        expired = stamp(active["target_end_utc"]) <= as_of
        st.caption(
            f"{LABELS[horizon]} · {'Expired' if expired else 'Saved trial'} · evaluated {local(issue(active))} ET"
        )
        p = active["probability_up"]
        st.write(
            f"SPY ↑ {pct(p)} · ↓ / flat {pct(1 - p)} · expected {pct(active.get('expected_return'))}"
        )
        st.caption(
            "Independent $10,000 flat trials · SPY return applies to the underlying only."
        )
    else:
        st.caption(
            f"{LABELS[horizon]} · ABSTAIN · no forward evaluation, probability or return"
        )
    st.dataframe(
        decision_table(active, horizon, as_of),
        hide_index=True,
        width="stretch",
        height=460,
    )
    if any(x["generated"] for x in options):
        render_options(options)
    if not features.empty:
        st.caption("Reconstructed 5m context · " + local(features.index[-1]) + " ET")
        st.write(" · ".join(regime(features)) or "Insufficient history")
        with st.expander("Regime evidence"):
            st.json(evidence(features))


def times(clock, row, latest, f):
    st.caption(
        f"Now {local(clock)} ET · Last visible candle {local(f.index[-1])} · Latest issue {local(issue(latest)) if latest else '—'} · In view {local(issue(row)) if row else '—'}"
    )
    with st.expander("Clock and forecast timing · ET"):
        st.write(
            "Dashboard", local(clock), " · Latest visible candle", local(f.index[-1])
        )
        st.write(
            "Latest issue",
            local(issue(latest)) if latest else "—",
            " · Selected",
            local(issue(row)) if row else "—",
        )
        if not row:
            return
        end = stamp(row["target_close_utc"]) if row.get("target_close_utc") else None
        if end:
            st.caption(
                f"Maturity {local(end)} ET · "
                + ("Matured" if end <= clock else str(end - clock) + " remaining")
            )
        start = row.get("bar_end") or row.get("input_session_close_utc")
        if start and row.get("cutoff"):
            st.caption(
                f"Input end to cutoff {(stamp(row['cutoff']) - stamp(start)).total_seconds():.3f}s · Cutoff to recorded issue {(issue(row) - stamp(row['cutoff'])).total_seconds():.3f}s"
            )
        st.caption(
            "Measured inference duration appears in Execution details for instrumented cycles. Legacy issue clocks can precede computation."
        )


def explain(root, r):
    if r.get("scope") != "Forward":
        from .tv_ml import explain as original

        original(root, r)
        return
    st.subheader("Forward feature contributions")
    df = pd.DataFrame(
        {
            name: r[name]
            for name in (
                "feature_values",
                "standardized_inputs",
                "coefficients",
                "contributions_log_odds",
            )
        }
    )
    st.bar_chart(df["contributions_log_odds"], horizontal=True)
    st.dataframe(df, width="stretch")
    st.caption(
        f"Intercept {r['intercept']:.5f} · {r['model_version']} · no post-fit calibration"
    )
    st.json(r, expanded=False)


def current_features(root, end):
    f = bars(root)
    return studies(f.loc[:end]) if not f.empty else pd.DataFrame()


def research_views(root):
    panel = st.selectbox(
        "Research diagnostics",
        [
            "Overview",
            "Model comparison",
            "Strategy performance",
            "Calibration audit",
            "Ablations and regimes",
        ],
    )
    if panel == "Overview":
        return
    if panel == "Calibration audit":
        from .forward_calibration import render

        render(root)
        return
    folder = artifacts(root)
    if not (folder / "metrics.csv").is_file():
        st.info("No local training results installed.")
        return
    st.caption(
        "Historical walk-forward reconstruction · Unpromoted · Session counts determine effective sample size."
    )
    if panel == "Strategy performance":
        from .forward_performance import render

        render(root)
    elif panel == "Model comparison":
        st.dataframe(
            pd.read_csv(folder / "metrics.csv"), hide_index=True, width="stretch"
        )
        st.caption(
            "Simulated trades here use the simple model comparator. Strategy performance applies the separate technical gates."
        )
        df = pd.read_csv(folder / "oos.csv")
        from .forward_performance import classification
        from .forward_models import point_loss

        st.dataframe(
            [classification(group) for _, group in df.groupby("horizon")],
            hide_index=True,
            width="stretch",
        )
        st.caption(
            "Sessions carry equal weight. Up threshold 50%. Calibration error uses ten fixed bins. Average precision summarizes the precision–recall curve."
        )
        metric = st.radio(
            "Rolling score", ["Accuracy", "Brier", "Log loss"], horizontal=True
        )
        df["score"] = {
            "Accuracy": (df.probability_up >= 0.5) == df.outcome,
            "Brier": (df.probability_up - df.outcome) ** 2,
            "Log loss": point_loss(df.outcome, df.probability_up),
        }[metric]
        window = st.slider("Rolling origin sessions", 2, 10, 5)
        rolling = (
            df.pivot_table(
                index="session", columns="horizon", values="score", aggfunc="mean"
            )
            .rolling(window)
            .mean()
        )
        st.line_chart(rolling)
    else:
        st.dataframe(
            pd.read_csv(folder / "ablations.csv"), hide_index=True, width="stretch"
        )
        st.dataframe(
            pd.read_csv(folder / "regimes.csv"), hide_index=True, width="stretch"
        )
