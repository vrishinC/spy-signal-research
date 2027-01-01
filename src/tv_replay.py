"""SPY replay on two distinct clocks. No calls to the collector or ledger writer."""

import hashlib
import json
from pathlib import Path
from time import monotonic

import pandas as pd
import streamlit as st

from .intraday import probability_up
from .paper import Limits, blank, stamp, transition
from .tv_analysis import add_sessions, build_payload, PATTERNS
from .tv_chart import render
from .tv_data import ET, WIDTHS, aggregate, bars, calendar
from .tv_ml import records
from .tv_portfolio import ledger, markers, summarize, LABELS
from .tv_signals import add_forecasts

MODEL = Path(__file__).resolve().parents[1] / "models/spy_intraday_model.json"
MODEL_SHA256 = "d3b53032718b1b04ff6ab3622216e8cadd8be1141a3815cd6a7afc9365ee0a60"
LOGISTIC = "Frozen intraday logistic"
RULE = "Three-bar trend · no model"
RECORDED = "Recorded"
REBUILT = "Reconstructed"
BAR = pd.Timedelta("5min")


def load_model():
    raw = MODEL.read_bytes()
    if hashlib.sha256(raw).hexdigest() != MODEL_SHA256:
        raise ValueError("Frozen intraday model checksum mismatch")
    return json.loads(raw)


def grid(day, timeframe="5m"):
    schedule = calendar(str(day), str(day))
    if schedule.empty:
        raise ValueError("No regular NYSE session")
    s = schedule.iloc[0]
    delta = pd.Timedelta(minutes=WIDTHS[timeframe])
    starts = pd.date_range(s.market_open, s.market_close, freq=delta, inclusive="left")
    return (starts + delta).where(starts + delta <= s.market_close, s.market_close)


def reconstructed(frame, day, cutoff, model_name=LOGISTIC):
    """Run the fixed model and the paper engine in memory on a completed prefix."""
    clock = stamp(cutoff)
    expected = grid(day)
    close = expected[-1]
    frame = frame.loc[
        (frame.index >= expected[0]) & (frame.index <= min(clock, close))
    ].copy()
    if not frame.index.equals(expected[expected <= clock]):
        raise ValueError("Reconstruction requires every five-minute bar from the open")
    if model_name not in (RULE, LOGISTIC):
        raise ValueError("Unknown reconstruction model")
    model = load_model() if model_name == LOGISTIC else None
    if model and str(day) <= model["trained_through"]:
        raise ValueError("Session overlaps the model training period")
    frame["available"] = frame.index
    forecasts = []
    ticks = []
    state = blank()
    strategy = "combined" if model else "technical"
    limits = Limits()
    for i, bar in enumerate(frame.itertuples()):
        t = bar.Index
        signals = {}
        if model and t < close:
            left = (close - t).total_seconds() / 60
            p = probability_up(model, bar.close, frame.close.iloc[0], left)
            forecasts.append(
                dict(
                    forecast_id="replay-" + t.isoformat(),
                    issued_at_utc=t.isoformat(),
                    bar_end=t.isoformat(),
                    probability_up=p,
                    price=bar.close,
                    model=LOGISTIC,
                    model_version=MODEL_SHA256,
                    scope="Reconstructed",
                    eligible=False,
                    data_quality="Completed bars · assumed instant availability",
                    horizon="Current session close versus regular open",
                    outcome=None,
                )
            )
            # The close/open benchmark never enters a trade. Both curves use the independent trend rule.
        if i >= 3:
            signals[strategy] = bool(bar.close > frame.close.iloc[i - 3 : i].mean())
        if bar.volume <= 0 or bar.close <= 0.005:
            continue
        q = dict(
            at=t.isoformat(),
            available=t.isoformat(),
            close=close.isoformat(),
            ask=bar.close + 0.005,
            bid=bar.close - 0.005,
            signals=signals,
            source="candle_proxy",
            size=1,
            halt=False,
        )
        events = []
        transition(strategy, state, q, limits, events, ticks[-1][0] if ticks else None)
        ticks.append((q, {strategy: state.copy()}, events))
    if clock >= close:
        for forecast in forecasts:
            forecast["outcome"] = int(frame.close.iloc[-1] > frame.open.iloc[0])
    return frame, forecasts, ticks, strategy


def recorded(root, day, cutoff, strategy="prior"):
    """Use the ledger as it was known. No synthetic predictions for missed slots."""
    clock = stamp(cutoff)
    frame = bars(Path(root), 5, as_of=clock)
    frame = frame.loc[frame.index.date == pd.Timestamp(day).date()]
    forecasts = [
        r
        for r in records(root, as_of=clock)
        if r["scope"] == "Intraday" and r["target_date"] == str(day) and r["eligible"]
    ]
    return frame, forecasts, ledger(root, clock), strategy


def view(
    data,
    day,
    timeframe,
    pattern_names,
    identity,
    panels=("Volume", "RSI"),
    overlays=("EMA 9", "EMA 21"),
):
    frame, forecasts, ticks, strategy = data
    visible = aggregate(frame, timeframe)
    # Technical windows cannot silently jump over a missing bar.
    expected = grid(day, timeframe)
    complete = visible.index.equals(expected[: len(visible)])
    payload = build_payload(
        visible,
        timeframe,
        identity=identity,
        overlays=overlays if complete else (),
        panels=panels if complete else ("Volume",),
        pattern_names=pattern_names if complete else (),
        height=505,
    )
    if not visible.empty:
        add_sessions(payload, visible, timeframe)
        published = visible.available.cummax()
        for event in payload["events"]:
            if event["kind"] == "pattern":
                t = pd.Timestamp(event["time"], unit="s", tz="UTC")
                availability = stamp(published.loc[t])
                event["time"] = availability.timestamp()
                event["detail"] = (
                    f"Reconstructed on {t.isoformat()} bar · observable {availability.isoformat()}"
                )
        for zone in payload["zones"]:
            end = pd.Timestamp(zone["end"], unit="s", tz="UTC")
            zone["label"] = (
                zone["label"].split(" · ")[0]
                + " · observable "
                + published.loc[end].isoformat()
            )
        add_forecasts(payload, forecasts, low=0.35, high=0.65)
        executions = markers(
            [
                row
                for row in ticks
                if stamp(row[0]["at"]).date() == pd.Timestamp(day).date()
            ],
            strategy,
        )
        if forecasts and forecasts[0]["scope"] == "Reconstructed":
            for execution in executions:
                execution["detail"] = execution["detail"].replace(
                    " · Combined", " · Three-bar comparator"
                )
        payload["events"] += executions
        for r in forecasts:
            if r.get("paper", "").startswith("Abstained"):
                payload["events"].append(
                    dict(
                        id="paper-skip:" + r["forecast_id"],
                        kind="abstain",
                        name="Paper abstention",
                        time=stamp(r["issued_at_utc"]).timestamp(),
                        detail=r["paper"],
                    )
                )
    return payload, summarize(ticks, strategy), complete


def recorded_steps(root, day, times, now):
    """Map each bar to its receipt window. Add a settlement step only if recorded."""
    until = stamp(now)
    stamps = []
    for path in (Path(root) / "intraday" / str(day)).glob("*.json"):
        row = json.loads(path.read_text())
        issued = stamp(row["issued_at_utc"])
        if issued <= until:
            stamps.append(issued)
    frame = bars(Path(root), 5)
    frame = frame.loc[frame.index.date == pd.Timestamp(day).date()]
    stamps.extend(t for t in frame.available if t <= until)
    stamps.extend(
        stamp(q["available"])
        for q, _, _ in ledger(root, until)
        if stamp(q["at"]).date() == pd.Timestamp(day).date()
    )
    close = grid(day)[-1]
    steps = []
    for end in times:
        if end > until:
            break
        clock = max([end] + [t for t in stamps if end <= t < end + BAR])
        steps.append((end, clock))
    if steps and steps[-1][0] == close:
        # A delayed official close can arrive long after the last intraday forecast.
        settlement = [
            stamp(json.loads(p.read_text())["available"])
            for p in (Path(root) / "intraday_outcomes" / str(day)).glob("*.json")
        ]
        after = [t for t in stamps + settlement if steps[-1][1] < t <= until]
        if after:
            steps.append((close, max(after)))
    return steps


def _transport(action):
    state = st.session_state
    pos = state.tvr_index
    if action in ("Play", "Resume"):
        state.tvr_playing = True
    else:
        state.tvr_playing = False
        state.tvr_index = {"Restart": 0, "Previous": pos - 1, "Next": pos + 1}.get(
            action, pos
        )
    state.tvr_tick = monotonic()


def render_replay(root):
    root = Path(root)
    state = st.session_state
    raw = bars(root, 5)
    if raw.empty:
        st.info("No archived SPY five-minute candles are available.")
        return
    recorded_days = sorted(
        {p.parent.name for p in (root / "intraday").glob("*/*.json")}
    )
    days = sorted({str(d) for d in raw.index.date})
    mode = st.radio(
        "Playback source",
        [RECORDED, REBUILT, "Forward study"],
        horizontal=True,
        key="tvr_source",
    )
    if mode == "Forward study":
        from .forward_replay import render_forward

        return render_forward(root, raw)
    actual = mode == RECORDED
    options = (
        recorded_days
        if actual
        else [d for d in days if raw.loc[d].index.equals(grid(d))]
    )
    if not options:
        st.info(
            "No issued intraday forecasts."
            if actual
            else "No complete five-minute sessions for reconstruction."
        )
        return
    left, middle, right = st.columns([1, 1, 2])
    day = left.selectbox("Session date", options[::-1], key="tvr_date_" + mode)
    timeframe = middle.selectbox("Timeframe", ["5m", "15m", "30m", "1h"], key="tvr_tf")
    choices = (
        [LOGISTIC]
        if actual
        else [LOGISTIC, RULE]
        if day > load_model()["trained_through"]
        else [RULE]
    )
    model = right.selectbox("Model", choices, key="tvr_model_" + mode)
    times = grid(day, timeframe)
    if actual:
        times = times[times <= pd.Timestamp.now(tz="UTC")]
    if not len(times):
        st.info("The first selected candle has not completed.")
        return
    a, b, c, d = st.columns(4)
    labels = [t.tz_convert(ET).strftime("%H:%M") for t in times]
    start = a.selectbox("Start ET", labels, key=f"tvr_start_{mode}_{day}_{timeframe}")
    begin = labels.index(start)
    end = b.selectbox(
        "End ET", labels[begin:][::-1], key=f"tvr_end_{mode}_{day}_{timeframe}"
    )
    speed = c.selectbox(
        "Playback speed",
        [1, 5, 10, 25, 50, 100],
        index=5,
        format_func=lambda x: f"{x}×",
        key="tvr_speed",
    )
    strategy = (
        d.selectbox(
            "Simulated sleeve", list(LABELS), format_func=LABELS.get, key="tvr_strategy"
        )
        if actual
        else "model"
    )
    if not actual:
        d.metric("Starting capital", "$10,000")
    if actual:
        st.caption(
            "RECORDED  ·  Original issues, paper receipts and settlement times. Candle updates may arrive in batches. Missed predictions remain blank."
        )
    else:
        st.caption(
            "RECONSTRUCTED  ·  Retrospective simulation on archived Robinhood bars. Technical comparator trades only. Assume immediate bar availability and a 1¢ spread. No live records are added."
        )
    with st.expander("Studies and playback assumptions"):
        from .tv_analysis import OVERLAYS, PANELS

        overlays = st.multiselect(
            "Overlays", OVERLAYS, default=["EMA 9", "EMA 21"], key="tvr_overlays"
        )
        panels = st.multiselect(
            "Panels",
            [p for p in PANELS if p != "Probability"],
            default=["Volume", "RSI"],
            key="tvr_panels",
        )
        patterns = st.multiselect(
            "Patterns",
            PATTERNS,
            default=["range_breakout", "range_breakdown", "hammer", "doji"],
            key="tvr_patterns",
        )
        st.caption(
            "Start sets the first cursor. Earlier candles supply the session history. Pattern annotations are reconstructed from the visible prefix. Times use New York. Forecast dots represent final close versus open. Replay does not predict the remaining return."
        )
        if not actual:
            st.caption(
                "Fixed technical rule before the model cutoff. The frozen logistic is a benchmark only. Simulated trades use the separate technical comparator. The technical rule targets long above the previous three closes’ mean. Fills wait for the next eligible observation. 1 bp slippage and $0.005 per share per fill."
            )
    times = times[begin : labels.index(end) + 1]
    steps = (
        recorded_steps(root, day, times, pd.Timestamp.now(tz="UTC"))
        if actual
        else [(t, t) for t in times]
    )
    identity = f"{mode}-{day}-{timeframe}-{model}-{strategy}-{start}-{end}"
    if state.get("tvr_identity") != identity:
        state.tvr_identity = identity
        state.tvr_index = 0
        state.tvr_playing = False
        state.tvr_tick = monotonic()
    period = WIDTHS[timeframe] * 60 / speed

    @st.fragment(run_every=period if state.tvr_playing else None)
    def player():
        elapsed = monotonic() - state.tvr_tick
        if state.tvr_playing and elapsed >= period * 0.95:
            state.tvr_index += 1
            state.tvr_tick = monotonic()
        state.tvr_index = max(0, min(state.tvr_index, len(steps) - 1))
        i = state.tvr_index
        if i == len(steps) - 1 and state.tvr_playing:
            state.tvr_playing = False
            st.rerun()
        controls = st.columns(6)
        for col, action, disabled in zip(
            controls,
            ["Play", "Pause", "Resume", "Restart", "Previous", "Next"],
            [
                state.tvr_playing or i == len(steps) - 1,
                not state.tvr_playing,
                state.tvr_playing or i == len(steps) - 1,
                i == 0 and not state.tvr_playing,
                i == 0,
                i == len(steps) - 1,
            ],
        ):
            if col.button(
                action, disabled=disabled, key="tvr_" + action, width="stretch"
            ):
                _transport(action)
                st.rerun()
        bar, clock = steps[i]
        report_step = i > 0 and steps[i - 1][0] == bar
        st.progress(
            (i + 1) / len(steps),
            text=f"{'Settlement' if report_step else bar.tz_convert(ET).strftime('%H:%M %Z')}  ·  {i + 1} / {len(steps)}  ·  As of {clock.isoformat()}",
        )
        data = (
            recorded(root, day, clock, strategy)
            if actual
            else reconstructed(raw, day, clock, model)
        )
        payload, summary, complete = view(
            data, day, timeframe, patterns, identity, panels, overlays
        )
        _, forecasts, ticks, k = data
        if not complete:
            st.warning(
                "Candle gap. Technical studies are paused until the prefix is complete."
            )
        if payload["candles"]:
            render(payload, key="tv_replay_chart")
        else:
            st.info("Waiting for the first eligible candle receipt.")
        current = (
            forecasts[-1]
            if forecasts and stamp(forecasts[-1]["bar_end"]) == bar
            else None
        )
        p = current["probability_up"] if current else None
        metrics = st.columns(4)
        metrics[0].metric("Up · close vs open", "—" if p is None else f"{p:.2%}")
        metrics[1].metric(
            "Equity", "—" if not summary else f"${summary['equity']:,.2f}"
        )
        metrics[2].metric(
            "Simulated P&L", "—" if not summary else f"${summary['pnl']:+,.2f}"
        )
        metrics[3].metric("SPY shares", str(summary["position"]) if summary else "—")
        settled = [r for r in forecasts if r.get("outcome") is not None]
        results = (
            f"{len(settled)} settled · {'Up' if settled[-1]['outcome'] else 'Down / flat'}"
            if settled
            else "No mature outcomes"
        )
        st.caption(
            f"{len(data[0])} five-minute bars  →  {'Studies updated' if complete and payload['candles'] else 'Studies waiting'}  →  {len(forecasts)} forecasts  →  {len(ticks)} paper marks through cutoff  →  {results}"
        )
        if ticks:
            q, s, _ = ticks[-1]
            pending = s[k]["pending"]
            st.caption(
                f"Last paper mark {q['available']}  ·  Pending {pending['side'] if pending else 'none'}  ·  Realized ${s[k]['realized']:+.2f}  ·  Unrealized ${s[k]['unrealized']:+.2f}"
            )
        if forecasts:
            with st.expander("Forecasts through this step"):
                st.dataframe(
                    [
                        {
                            "Issued UTC": r["issued_at_utc"],
                            "Up (%)": round(100 * r["probability_up"], 3),
                            "Outcome": {0: "Down / flat", 1: "Up"}.get(
                                r["outcome"], "Pending"
                            ),
                        }
                        for r in reversed(forecasts)
                    ],
                    hide_index=True,
                    width="stretch",
                )

    player()
