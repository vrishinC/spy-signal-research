"""Local read-only research terminal. Only explicit preferences write to disk."""

import json
from html import escape
from importlib import import_module
from pathlib import Path
import pandas as pd
import streamlit as st
from . import tv_analysis as ta, tv_chart, tv_signals as sig
from .live import atomic_json
from .paper import STRATEGIES
from .providers.base_provider import now, stamp
from .tv_data import ET, WIDTHS, bars, chart_frame, calendar, epoch
from .tv_telemetry import cycle, stage, stage_table

ROUTES = {
    "Live Algorithm": None,
    "Historical Replay": ("tv_replay", "render_replay"),
    "Recorded Forecasts": ("tv_ml", "render_forecasts"),
    "Technical Analysis": None,
    "Options Intelligence": ("tv_markets", "render_options"),
    "Market Correlations": ("tv_markets", "render_correlations"),
    "Feature Intelligence": ("tv_ml", "render_features"),
    "Machine Learning Performance": ("tv_ml", "render_performance"),
    "Paper Portfolio": ("tv_portfolio", "render_portfolio"),
    "Trade Journal": ("tv_portfolio", "render_journal"),
    "System Health": ("tv_health", "render_health"),
    "Agent Monitoring": ("tv_health", "render_agents"),
    "Validation Reports": None,
    "Settings": None,
}
DEFAULTS = dict(
    timeframe="5m",
    overlays=["EMA 9", "EMA 21", "VWAP"],
    panels=["Volume", "Probability"],
    patterns=["range_breakout", "range_breakdown"],
    timezone=ET,
    height=510,
    period=34,
    low=45,
    high=55,
)
INTERVALS = [*WIDTHS, "1D", "1W"]
CSS = """<style>
[data-testid="stMainBlockContainer"]{max-width:1950px;padding:3.4rem 2.1rem 3rem}
[data-testid="stSidebar"]{background:#0e1826;border-right:1px solid #253143}
[data-testid="stSidebarUserContent"]{padding:2.1rem 1.1rem 1rem}
[data-testid="stSidebar"] [role=radiogroup]{gap:4px}
[data-testid="stSidebar"] [role=radiogroup] label{padding:5px 2px}
[data-testid="stSidebar"] [role=radiogroup] label:has(input:checked){background:#19383f;border-radius:6px}
[data-testid="stSidebar"] p {font-size:.875rem}
[data-testid="stMetricValue"]{font-size:1.65rem;font-variant-numeric:tabular-nums}
[data-testid="stHeader"]{height:2.6rem}
[data-testid="stCaptionContainer"]{color:#aabbd1}
h1{font-size:1.65rem;letter-spacing:-.035em}
h2{font-size:1.4rem}h3{font-size:1.15rem}
.osbrand{font-size:1.26rem;font-weight:750;letter-spacing:-.04em;margin:0 0 12px}
.osbrand span,.mint{color:#56dec4}
.rose{color:#ff9ca1}
.strip{display:flex;align-items:center;gap:1.3rem;flex-wrap:wrap;border-bottom:1px solid #273549;padding:.2rem 0 1rem;margin-bottom:0}
.quote{font-size:1.65rem;letter-spacing:-.04em;font-weight:650}
.strip small,.kicker{font-size:.7rem;letter-spacing:.09em;font-weight:650;text-transform:uppercase;color:#a6b9d2}
.strip b{font-weight:550;font-size:.94rem}.strip div{line-height:1.28}
.prob{font-variant-numeric:tabular-nums;font-size:2.05rem;letter-spacing:-.04em;font-weight:640}
.split{display:flex;justify-content:space-between;gap:8px;font-size:.83rem;line-height:1.75}
.track{height:6px;background:#ef828f;border-radius:6px;margin:.35rem 0 .8rem;overflow:hidden}
.track div{height:100%;background:#45d1ae}
@media(max-width:880px){[data-testid="stMainBlockContainer"]{padding:3.5rem .85rem 2rem}.strip{gap:.7rem}}
</style>"""


def load(path):
    if not path.exists():
        return {}
    data = json.loads(path.read_text())
    if not isinstance(data, dict):
        raise ValueError("Invalid record")
    return data


def preferences(root):
    file = root / "operations" / "chart_preferences.json"
    try:
        data = load(file)
        prefs = {k: data.get(k, v) for k, v in DEFAULTS.items()}
        if prefs["timeframe"] not in INTERVALS or prefs["timezone"] not in (ET, "UTC"):
            raise ValueError
        for key, choices in (
            ("overlays", ta.OVERLAYS),
            ("panels", ta.PANELS),
            ("patterns", ta.PATTERNS),
        ):
            if not isinstance(prefs[key], list) or not set(prefs[key]) <= set(choices):
                raise ValueError
        for k, a, b in [
            ("height", 380, 1000),
            ("period", 2, 250),
            ("low", 1, 49),
            ("high", 51, 99),
        ]:
            if type(prefs[k]) is not int or not a <= prefs[k] <= b:
                raise ValueError
        return prefs
    except (OSError, ValueError, TypeError):
        return DEFAULTS.copy()


def settings(root):
    p = preferences(root)
    st.caption(
        "These chart defaults are shared by browsers on this installation. Saving affects visualization only."
    )
    with st.form("preferences"):
        a, b = st.columns(2)
        p["timeframe"] = a.selectbox(
            "Starting timeframe", INTERVALS, INTERVALS.index(p["timeframe"])
        )
        p["timezone"] = b.selectbox(
            "Chart clock", [ET, "UTC"], int(p["timezone"] == "UTC")
        )
        p["height"] = a.slider("Chart height", 380, 1000, p["height"], 10)
        p["period"] = b.number_input("Custom moving average", 2, 250, p["period"])
        p["overlays"] = st.multiselect("Price overlays", ta.OVERLAYS, p["overlays"])
        p["panels"] = st.multiselect("Lower panels", ta.PANELS, p["panels"])
        p["patterns"] = st.multiselect(
            "Pattern confirmations", ta.PATTERNS, p["patterns"]
        )
        st.caption(
            "Experimental display thresholds in percent. No validated trading thresholds are applied."
        )
        a, b = st.columns(2)
        p["low"] = a.number_input("Bearish at or below", 1, 49, p["low"])
        p["high"] = b.number_input("Bullish at or above", 51, 99, p["high"])
        if st.form_submit_button("Save chart defaults", type="primary"):
            atomic_json(root / "operations" / "chart_preferences.json", p)
            st.success("Saved on this Mac.")
    st.toggle(
        "Extended hours",
        False,
        disabled=True,
        help="The validated OHLCV feed contains regular exchange sessions only.",
    )
    st.caption(
        "Price studies are bar-close reconstructions. Forecasts and simulated trades retain their original timestamps. No brokerage orders are submitted."
    )


@st.cache_data(show_spinner=False, max_entries=8)
def _detectors(frame):
    return ta.detect(frame)


def market(t):
    day = t.tz_convert(ET).date()
    schedule = calendar(str(day), str(day + pd.Timedelta(days=12)))
    state = "Closed"
    deadline = None
    for row in schedule.itertuples():
        if row.market_open <= t < row.market_close:
            state = "Open"
        target = max(
            row.market_open + pd.Timedelta("5min10s"),
            t.floor("5min") + pd.Timedelta(seconds=10),
        )
        if target <= t:
            target += pd.Timedelta(minutes=5)
        if target < row.market_close:
            deadline = target
            break
    return state, deadline


def strip(symbol, tf, f, values, scope, clock, tz):
    end = f.index[-1]
    p = f.close.iloc[-1]
    prev = values.get("Previous close")
    delta = "—"
    if prev is not None and pd.notna(prev.iloc[-1]):
        d = p - prev.iloc[-1]
        delta = f"{d:+.2f}  ({d / prev.iloc[-1]:+.2%})"
    state, _ = market(clock)
    age = clock - end
    label = (
        "Historical"
        if state == "Closed" or age > pd.Timedelta("1h")
        else "Delayed"
        if age > pd.Timedelta("7min")
        else "Last completed"
    )
    src = "Robinhood" if tf in WIDTHS else "NexusTrade"
    stamp_label = end.tz_convert(tz).strftime("%b %d • %H:%M %Z")
    st.markdown(
        f"""<div class="strip"><div><small>{symbol} · {tf}</small><br><span class="quote">${p:,.2f}</span></div>
    <div><small>vs prior close</small><br><b class="{"rose" if delta.startswith("-") else "mint"}">{delta}</b></div>
    <div><small>NYSE · {state}</small><br><b>{src}</b></div><div><small>{label} bar</small><br><b>{stamp_label}</b></div>
    <div><small>Live monitor · read only</small><br><b>{scope} </b></div></div>""",
        unsafe_allow_html=True,
    )


def close_note(root, end, price):
    """Compare only identical bar ends. Never replace the archived intraday mark."""
    try:
        daily = bars(root, 0)
    except (OSError, KeyError, ValueError, TypeError):
        st.caption("Daily comparison unavailable. Check System Health.")
        return
    if end in daily.index:
        close = daily.at[end, "close"]
        if round(float(price), 2) != round(float(close), 2):
            st.caption(
                f"Closing prices differ · Robinhood intraday ${price:,.2f} · NexusTrade daily ${close:,.2f}. "
                "Forward outcomes use the intraday series. Daily benchmarks use session bars."
            )


def summary(row, prior, tz):
    if not row:
        st.caption(
            "No saved forecast for these filters. Choose a different session or model."
        )
        return
    p = row.get("probability_up")
    if p is None:
        st.write("Abstained")
        st.caption(row.get("reason", "Unavailable"))
        return
    b = row.get("baseline_probability")
    ref = prior.get("probability_up") if prior else None
    change = "—" if ref is None else f"{100 * (p - ref):+.2f} pp"
    diff = "—" if b is None else f"{100 * (p - b):+.2f} pp"
    title = (
        "Daily · fixed benchmark"
        if row.get("model_is_constant_prior")
        else row["scope"]
    )
    if row.get("model_is_constant_prior"):
        if "Archived benchmark artifact unverified" in row.get("eligibility_notes", []):
            st.warning("Saved value only · archived benchmark artifact unverified")
        st.caption(
            "Historical frequency only · no trained daily estimator or live features"
        )
    elif title == "Daily":
        st.caption("Daily shadow candidate · unapproved")
    elif title == "Forward":
        st.caption("Experimental shadow · unapproved")
    if stamp(row.get("target_end_utc") or row["target_close_utc"]) <= now():
        st.caption("Historical · target window ended")
    st.markdown(
        f"""<div class="kicker">{title} · probability up</div><div class="prob">{escape(sig.pct(p))}</div>
    <div class="split"><span class="mint">Up {escape(sig.pct(p))}</span><span class="rose">Down / flat {escape(sig.pct(1 - p))}</span></div>
    <div class="track"><div style="width:{p * 100:.3f}%"></div></div>
    <div class="split">Previous <b>{escape(sig.pct(ref))}</b></div><div class="split">Change <b>{change}</b></div>
    <div class="split">Baseline <b>{escape(sig.pct(b))}</b></div><div class="split">vs baseline <b>{diff}</b></div>""",
        unsafe_allow_html=True,
    )
    st.caption(
        f"{row.get('model', '—')} · {str(row.get('model_version', ''))[:9]}  \n{sig.issue(row).tz_convert(tz):%b %d · %H:%M:%S %Z}  \n{row.get('horizon', '—')}"
    )
    if row.get("regimes"):
        st.markdown("**Recorded regime** · " + ", ".join(row["regimes"]))
    elif row["scope"] == "Intraday":
        st.caption("Original model stored no regime. See reconstructed context below.")
    for direction in [1, -1]:
        top = next(
            ((name, v) for name, v in sig.ranked(row) if v * direction > 0), None
        )
        if top:
            name, v = top
            st.markdown(
                f'<div class="split"><span>{escape(name)}</span><b class="{"mint" if direction > 0 else "rose"}">{v:+.3f}</b></div>',
                unsafe_allow_html=True,
            )
    st.caption("Feature effects in log odds · Experimental")


def monitor(root, clock):
    status = load(root / "operations/status.json")
    st.markdown("**Execution**")
    if not status.get("at"):
        st.caption("No scheduler heartbeat.")
        return
    t = stamp(status["at"])
    state, deadline = market(clock)
    current = pd.Timedelta(0) <= clock - t < pd.Timedelta("7min")
    st.caption(
        f"Worker · {t.tz_convert(ET):%H:%M:%S %Z} · {'stale' if not current else 'errors' if status.get('errors') else 'checked in'}"
    )
    if status.get("forward_research"):
        st.caption("Forward · " + status["forward_research"])
    count = status.get("session_coverage")
    if count:
        st.write(
            f"{count['forecasts']} / {count['due']} saved · {count['missed']} missed"
        )
    if deadline is not None and current and state == "Open":
        seconds = int((deadline - clock).total_seconds())
        if seconds <= 310:
            st.caption(
                f"Next scheduled attempt in {seconds // 60}m {seconds % 60:02d}s · refreshes every 30s"
            )
    if status.get("errors"):
        st.warning("Worker reported errors. See System Health.")


def execution(root, chart):
    with st.expander("Execution details · 15 stages"):
        folders = sorted((root / "operations/cycles").glob("????-??-??"), reverse=True)
        records = {"This chart refresh": chart}
        if folders:
            folder = st.selectbox(
                "Cycle date (UTC)", folders, format_func=lambda p: p.name
            )
            for path in sorted(folder.glob("*.json"), reverse=True):
                records[str(pd.Timestamp(int(path.stem), unit="ns", tz="UTC"))] = path
        options = list(records)
        label = st.selectbox("Inspect run", options, index=int(len(options) > 1))
        run = records[label]
        if isinstance(run, Path):
            run = load(run)
        st.caption(
            "UTC · Timings include nested operations. Daily pattern work shares the feature timer. Dashboard time ends at component dispatch."
        )
        if run.get("errors"):
            st.warning(", ".join(run["errors"]))
        st.dataframe(pd.DataFrame(stage_table(run)), hide_index=True, width="stretch")


def filters(rows, defaults):
    with st.popover("Signals", use_container_width=True):
        scopes = list(dict.fromkeys(r["scope"] for r in rows))
        kinds = st.multiselect(
            "Direction", list(sig.KINDS), list(sig.KINDS), format_func=sig.KINDS.get
        )
        versions = list(
            dict.fromkeys(r["model_version"] for r in rows if r.get("model_version"))
        )
        model = st.selectbox(
            "Model version",
            [None, *versions],
            format_func=lambda s: s[:16] if s else "All versions",
        )
        regime = st.selectbox(
            "Market regime",
            [None, *sorted({v for r in rows for v in r.get("regimes") or []})],
            format_func=lambda x: x or "Any regime",
        )
        outcome = st.selectbox(
            "Outcome at 50% decision boundary",
            [None, "Correct", "Incorrect"],
            format_func=lambda x: x or "All incl. pending",
        )
        conf = st.slider("Confidence %", 50, 100, (50, 100))
        low = st.slider("Experimental bear ≤", 1, 49, defaults["low"]) / 100
        high = st.slider("Experimental bull ≥", 51, 99, defaults["high"]) / 100
        markers = st.checkbox("Forecast markers", True)
        trades = st.selectbox(
            "Simulated executions",
            [None, *STRATEGIES],
            format_func=lambda s: s or "Hidden",
        )
    visible = [r for r in rows if r["scope"] in scopes]
    return (
        list(sig.filtered(visible, low, high, kinds, conf, model, regime, outcome)),
        low,
        high,
        markers,
        trades,
        scopes,
    )


def study_table(values, f, tf, period):
    st.caption(
        f"{tf} · as of {f.index[-1].isoformat()} · missing values reflect warm-up or an unavailable input. The intraday model uses price and time only."
    )
    details = []
    for name, series in values.items():
        used = {
            "RSI": "technical_rsi_14",
            "SMA 10": "ma_gap_10",
            "SMA 50": "ma_gap_50",
            "Realized volatility": "vol_20",
            "Relative volume": "volume_ratio_20",
        }.get(name)
        rows = series if isinstance(series, tuple) else (series,)
        details.append(
            {
                "Study": name,
                "Last": " / ".join(
                    f"{v.iloc[-1]:,.4f}" if pd.notna(v.iloc[-1]) else "—" for v in rows
                ),
                "Parameters": ta.PARAMETERS.get(
                    name,
                    str(period)
                    if name.startswith("Custom")
                    else "First 30 minutes"
                    if name.startswith("Opening")
                    else name,
                ),
                "Daily model relationship": ("Related · " + used)
                if used
                else "Reference only",
            }
        )
    st.dataframe(details, hide_index=True, width="stretch")
    name = st.selectbox("Inspect study history", list(values))
    lines = values[name]
    frame = pd.concat(lines if isinstance(lines, tuple) else [lines], axis=1).loc[
        f.index
    ]
    frame.columns = (
        [name]
        if len(frame.columns) == 1
        else (["MACD", "Signal"] if name == "MACD" else ["Upper", "Lower"])
    )
    st.dataframe(frame.iloc[::-1], height=180, width="stretch")


def inspect_pattern(f, raw, selected, rows, tf):
    from .tv_rules import criteria

    _, name, ts = selected.split(":")
    t = pd.Timestamp(int(ts), unit="s", tz="UTC")
    st.subheader(name.replace("_", " ").title())
    st.write(criteria(name))
    details = ta.describe_pattern(f, raw, name, t)
    st.dataframe(
        [{"Measure": k, "Value": str(v)} for k, v in details.items()],
        hide_index=True,
        width="stretch",
    )
    st.caption(
        "Onsets only. Bar-close reconstruction uses the selected history. Source availability includes the entire prefix. The range measures uncertainty under independence and can understate it for overlapping or clustered observations. Strength measures price movement, not predictive skill."
    )
    if tf == "1D":
        key = "pattern_" + name
        matches = [
            r
            for r in rows
            if r.get("feature_date") == str(t.date())
            and key in r.get("contributions_log_odds", {})
        ]
        for r in matches:
            st.write(
                f"Recorded {r['target_date']} · {key} {r['contributions_log_odds'][key]:+.5f} log odds"
            )
        if matches:
            return
    st.caption("Reference study. No matching daily feature attribution.")


def _view(root, technical):
    from . import forward_ui as fw

    prefs = preferences(root)
    clock = now()
    header = st.empty()
    a, b, c, d, e = st.columns([1, 1, 1.6, 1.2, 1.15], vertical_alignment="bottom")
    symbol = a.selectbox("Symbol", ["SPY", "QQQ"])
    intervals = INTERVALS if symbol == "SPY" else ["1D", "1W"]
    tf = b.selectbox(
        "Interval",
        intervals,
        intervals.index(prefs["timeframe"]) if prefs["timeframe"] in intervals else 0,
    )
    ranges = [
        "Latest session",
        "Last 5 sessions",
        "Last 90 bars",
        "All history",
        "Custom dates",
    ]
    span = c.selectbox("Window", ranges, 2 if tf in ["1h", "4h", "1D", "1W"] else 0)
    with d.popover("Studies", use_container_width=True):
        overlays = st.multiselect("Overlays", ta.OVERLAYS, prefs["overlays"])
        panels = st.multiselect(
            "Synchronized panels",
            ta.PANELS,
            prefs["panels"]
            if not technical
            else ["Volume", "RSI", "MACD", "MACD histogram"],
        )
        patterns = st.multiselect(
            "Patterns",
            ta.PATTERNS,
            ["range_breakout", "range_breakdown"] if technical else prefs["patterns"],
            format_func=lambda x: x.replace("_", " ").title(),
        )
        period = st.number_input("Custom average period", 2, 250, prefs["period"])
        height = st.slider("Plot height", 380, 1000, prefs["height"], 10)
        st.caption(
            "Opening levels need 1–30 minute bars. VWAP resets at the regular open. Permanent defaults are under Settings."
        )
    with cycle(kind="chart") as report:
        with stage(1, "Local validated bar archive") as receipt:
            f = chart_frame(root, tf, symbol)
            receipt["count"] = len(f)
        if f.empty:
            st.info(f"No completed {symbol} bars at {tf}. Try a different timeframe.")
            return
        dates = f.index.tz_convert(ET).date
        start = f.index[0]
        if span == "Latest session":
            start = f.index[dates == dates[-1]][0]
        elif span == "Last 5 sessions":
            start = f.index[dates >= sorted(set(dates))[-5:][0]][0]
        elif span == "Last 90 bars":
            start = f.index[-90:][0]
        elif span == "Custom dates":
            pair = st.date_input(
                "Sessions in Eastern Time",
                (dates[0], dates[-1]),
                min_value=dates[0],
                max_value=dates[-1],
            )
            if len(pair) != 2 or not any((dates >= pair[0]) & (dates <= pair[1])):
                st.info("Choose two dates containing a complete exchange bar.")
                return
            start = f.index[dates >= pair[0]][0]
            f = f.loc[dates <= pair[1]]
        view = f.loc[start:]
        first = str(start.tz_convert(ET).date())
        last = str(f.index[-1].tz_convert(ET).date())
        if tf == "1W":
            first = str((start - pd.Timedelta(days=6)).date())
        saved = fw.records(root, clock) if symbol == "SPY" else []
        available = {
            r["horizon"]
            for r in saved
            if first <= r["target_date"] <= last and stamp(r["target_end_utc"]) > clock
        }
        horizon, mode, all_rows, layers, cfg = fw.controls(available)
        if not layers["Chart patterns"]:
            patterns = []
        if not layers["Technical indicators"]:
            overlays = []
            panels = [x for x in panels if x in ("Volume", "Probability")]
        if not layers["ML forecasts"]:
            panels = [x for x in panels if x != "Probability"]
        forward, rows = (
            fw.context(root, clock, horizon, saved) if symbol == "SPY" else ([], [])
        )
        features = (
            fw.current_features(root, f.index[-1])
            if symbol == "SPY"
            else pd.DataFrame()
        )
        if symbol == "SPY" and horizon == "benchmark":
            st.caption(
                "Close vs regular open · Reconstructed training prior where available · This benchmark cannot issue trades."
            )
        if symbol == "SPY" and horizon in fw.HORIZONS and not rows:
            st.info(
                "Awaiting a genuine post-freeze issue for this horizon. Historical reconstructions are available in Historical Replay."
            )
        choices = [
            r
            for r in rows
            if first <= r["target_date"] <= last
            and (span != "Last 90 bars" or sig.issue(r) >= start)
        ]
        with e:
            selected_rows, low, high, markers, trades, scopes = filters(choices, prefs)
        with stage(4, f"{symbol} · {tf}", len(f)):
            values = ta.studies(f, tf, period)
        raw = None
        if patterns:
            with stage(5, "Completed bars", len(f)):
                raw = _detectors(f)
        with header.container():
            strip(
                symbol,
                tf,
                f,
                values,
                fw.LABELS[horizon] if symbol == "SPY" else "Reference",
                clock,
                prefs["timezone"],
            )
            if symbol == "SPY" and tf in WIDTHS and market(clock)[0] == "Closed":
                close_note(root, f.index[-1], f.close.iloc[-1])
        with stage(15, "Streamlit · local component", len(view)):
            payload = ta.build_payload(
                f,
                tf,
                overlays=overlays,
                panels=panels,
                pattern_names=patterns,
                identity=f"{symbol}/{tf}/{span}/{start if span == 'Custom dates' else ''}",
                timezone=prefs["timezone"],
                symbol=symbol,
                start=start,
                period=period,
                height=height,
                values=values,
                raw=raw,
            )
            ta.add_sessions(payload, view, tf)
            if layers["ML forecasts"]:
                sig.add_forecasts(
                    payload, selected_rows, low, high, "Probability" in panels, markers
                )
            details = fw.annotate(
                payload, selected_rows, all_rows, layers, cfg, low, high, rows, markers
            )
            if tf == "5m" and layers["Regime background"] and not features.empty:
                fw.bands(payload, features)
            if trades and symbol == "SPY":
                for r in choices:
                    if r.get("paper", "").startswith("Abstained"):
                        payload["events"].append(
                            dict(
                                id="skip:" + r["forecast_id"],
                                time=sig.issue(r).timestamp(),
                                kind="abstain",
                                name="Paper abstention",
                                detail=r["paper"],
                            )
                        )
            if trades and symbol == "SPY":
                from .tv_portfolio import trade_events

                for ev in trade_events(root, as_of=clock, strategy=trades):
                    ds = str(
                        pd.Timestamp(ev["time"], unit="s", tz="UTC")
                        .tz_convert(ET)
                        .date()
                    )
                    if first <= ds <= last and (
                        span != "Last 90 bars" or ev["time"] >= epoch(start)
                    ):
                        payload["events"].append(ev)
            left, right = st.columns([2.1, 1.15], gap="medium")
            with left:
                payload["followLatest"] = mode == "Follow latest"
                selected = tv_chart.render(
                    payload, key="terminal_chart_" + horizon + "_" + mode
                )
                if mode == "Follow latest":
                    if selected:
                        st.caption(
                            "Switch to Inspect historical forecast to pin a selection in the side panel."
                        )
                    selected = None
                elif selected_rows:
                    by_id = {r["forecast_id"]: r for r in selected_rows}
                    default = (
                        details[selected][0]["forecast_id"]
                        if selected in details
                        else selected
                    )
                    ids = list(reversed(by_id))
                    selected = st.selectbox(
                        "Inspect issue",
                        ids,
                        index=ids.index(default) if default in ids else 0,
                        format_func=lambda k: (
                            fw.local(sig.issue(by_id[k]))
                            + " · "
                            + str(by_id[k].get("model", ""))
                            + " · "
                            + sig.pct(by_id[k].get("probability_up"))
                        ),
                        key="selected_" + str(default) + horizon,
                    )
                    if default and default.startswith("pattern:") and raw is not None:
                        inspect_pattern(f, raw, default, rows, tf)
                    for key, (record, decision) in details.items():
                        if record["forecast_id"] == selected:
                            with st.expander(
                                decision["signal"] + " · decision details"
                            ):
                                st.json(decision)
            pick = next(
                (r for r in selected_rows if r["forecast_id"] == selected), None
            )
            row = pick or next(
                (
                    r
                    for r in reversed(selected_rows)
                    if r.get("probability_up") is not None
                ),
                None,
            )
            with right.container(border=True):
                prior = next(
                    (
                        r
                        for r in reversed(rows)
                        if row
                        and r.get("model_version") == row.get("model_version")
                        and sig.issue(r) < sig.issue(row)
                        and r.get("probability_up") is not None
                    ),
                    None,
                )
                if symbol == "SPY":
                    st.caption("SELECTED FORECAST" if pick else "LATEST IN VIEW")
                    with st.expander(
                        "Forecast details", expanded=horizon == "benchmark"
                    ):
                        summary(row, prior, prefs["timezone"])
                else:
                    st.caption("QQQ is a comparison series. Forecasts belong to SPY.")
                if symbol == "SPY":
                    prefix = (
                        features.loc[: stamp(row["bar_end"])]
                        if row and row.get("bar_end")
                        else features
                    )
                    fw.intelligence(root, row, prefix, horizon, clock)
                monitor(root, clock)
    if symbol == "SPY":
        fw.times(clock, row, rows[-1] if rows else None, view)
        with st.expander(
            "Multi-Horizon Prediction Matrix", expanded=horizon in fw.HORIZONS
        ):
            fw.matrix(forward, sig.issue(pick) if pick else clock)
        fw.research_views(root)
        if len(choices) and horizon == "benchmark":
            st.caption(
                "The latest forecast targets the regular close versus open. No forward trade uses this probability."
            )
    st.caption(
        f"{len(view):,} bars · {len(selected_rows)} records · {first} to {last} ET · Regular hours · Source received {f.available.iloc[-1]:%Y-%m-%d %H:%M:%S UTC}. Markers snap forward to the next bar end. Dots show saved forecasts only."
    )
    if selected and selected.startswith("pattern:") and raw is not None:
        inspect_pattern(f, raw, selected, rows, tf)
    if patterns:
        st.caption(
            "Patterns reconstruct completed prices. Select a confirmation for the historical window, input availability and follow-through. The detector warms up on the first 40 loaded bars, including earlier sessions."
        )
    if trades and symbol == "SPY":
        from .tv_portfolio import ledger

        ticks = ledger(
            root, as_of=min(clock, pd.Timestamp(last, tz=ET) + pd.DateOffset(days=1))
        )
        equity = {
            stamp(q["available"]): s[trades]["equity"]
            for q, s, _ in ticks
            if str(stamp(q["available"]).tz_convert(ET).date()) >= first
        }
        if equity:
            st.caption(f"Paper equity · {trades} · USD · recorded marks only")
            st.line_chart(pd.Series(equity, name="Equity"), height=155)
    if pick:
        fw.explain(root, pick)
    if technical:
        study_table(values, view, tf, period)
        if raw is not None:
            counts = {
                name: int(ta.onsets(raw, name).loc[start:].sum()) for name in patterns
            }
            st.write("New confirmations in view", counts)
    else:
        execution(root, report)
        if row and not pick and st.toggle("Explain the latest forecast in view"):
            fw.explain(root, row)


def problem(exc):
    st.error(
        "Unable to display this view from the saved records. Check System Health and data availability."
    )
    with st.expander("Diagnostic details"):
        st.code(
            type(exc).__name__ + " · " + str(exc).replace(str(Path.home()), "~")[:200]
        )


@st.fragment(run_every=30)
def live(root):
    try:
        _view(root, False)
    except (OSError, ValueError, IndexError, TypeError, KeyError, RuntimeError) as exc:
        problem(exc)


def reports(root):
    base = Path(__file__).resolve().parents[1]
    reports = sorted((base / "reports").glob("*.md"))
    if reports:
        path = st.selectbox(
            "Report", reports, format_func=lambda p: p.stem.replace("_", " ").title()
        )
        st.markdown(path.read_text())
    else:
        st.info("No reports installed.")
    if st.toggle("Show original research library"):
        from .monitor_dashboard import library

        library(root)


def navigation(root):
    st.markdown(CSS, unsafe_allow_html=True)
    st.sidebar.markdown(
        '<div class="osbrand"><span>◈</span> OptionsSignal</div>',
        unsafe_allow_html=True,
    )
    routes = list(ROUTES)
    page = st.sidebar.radio("Workspace", routes, label_visibility="collapsed")
    st.sidebar.caption(
        "Local research · Paper only  \nNYSE sessions · Times in ET unless labeled"
    )
    if page != "Live Algorithm":
        st.title(page)
    try:
        if page == "Live Algorithm":
            live(root)
        elif page == "Technical Analysis":
            _view(root, True)
        elif page == "Validation Reports":
            reports(root)
        elif page == "Settings":
            settings(root)
        else:
            mod, fn = ROUTES[page]
            getattr(import_module("." + mod, __package__), fn)(root)
    except (OSError, ValueError, IndexError, TypeError, KeyError, RuntimeError) as exc:
        problem(exc)
    return True
