"""Replay decisions on archived forward issues or on held-out rolling fits."""

import math
from functools import lru_cache

import pandas as pd
import streamlit as st

from .forward_archive import artifacts, expected, records
from .forward_signals import HORIZONS, Rule, equity, event, transitions
from .providers.base_provider import stamp
from .tv_data import ET, bars, calendar
from .tv_signals import add_forecasts

# Exclude every label, return realization, future price, and full-day count at read time.
INPUTS = """bar_end session target_end_utc entry_utc price horizon model_version
probability_up expected_return baseline_probability training_cutoff_utc regime
trend_sign rsi volume_ratio macd vwap_gap breakout""".split()
STEP = pd.Timedelta("5min")


@lru_cache(maxsize=2)
def _read(path, mtime):
    return pd.read_csv(path, usecols=INPUTS)


def source(root):
    path = artifacts(root) / "oos.csv"
    return (
        _read(path, path.stat().st_mtime_ns)
        if path.exists()
        else pd.DataFrame(columns=INPUTS)
    )


def historical(table, frame, day, horizon, clock):
    clock = stamp(clock)
    visible = frame.loc[:clock]
    data = table[(table.session == day) & (table.horizon == horizon)]
    rows = []
    for r in data[INPUTS].to_dict("records"):
        t = stamp(r["bar_end"])
        if t > clock:
            continue
        end = stamp(r["target_end_utc"])
        entry = stamp(r["entry_utc"])
        planned = (
            calendar(str(end.date()), str(end.date())).iloc[0].market_open
            if horizon == "next"
            else t + STEP
        )
        if (
            t not in visible.index
            or str(t.date()) != day
            or not math.isclose(r["price"], visible.at[t, "close"])
            or expected(t, horizon) != end
            or planned != entry
            or stamp(r["training_cutoff_utc"]) >= pd.Timestamp(day, tz=ET)
        ):
            raise ValueError(
                "Invalid forward study clock, training split or reference price"
            )
        r.update(
            scope="Walk-forward",
            issued_at_utc=t.isoformat(),
            target_date=day,
            forecast_id=f"study-{horizon}-{t.isoformat()}",
            model="Historical rolling fit",
            regimes=str(r["regime"]).split(" · "),
            eligible=False,
            outcome=None,
            data_quality="Bar-close reconstruction",
        )
        if end in visible.index:
            base = visible.at[entry + STEP, "open"] if horizon == "next" else r["price"]
            r["outcome"] = int(visible.at[end, "close"] > base)
        rows.append(r)
    return sorted(rows, key=lambda r: r["bar_end"])


def simulate(rows, frame, clock, show_all=False, manage=False):
    """Consume a visible price prefix. Single long lot with a precommitted timed exit."""
    clock = stamp(clock)
    visible = frame.loc[:clock]
    rule = Rule()
    cash = 10000.0
    qty = 0
    order = None
    sell_at = None
    events = []
    last = None
    history = []
    by_time = {
        stamp(r["bar_end"]): r for r in rows if stamp(r["issued_at_utc"]) <= clock
    }
    for t, bar in visible.iterrows():
        if order:
            r, d = order
            start = stamp(r["entry_utc"])
            end = stamp(r["target_end_utc"])
            opening = r["horizon"] == "next"
            due = start + STEP if opening else start
            if not qty and t >= due:
                px = bar.open if opening else bar.close
                if (
                    t == due
                    and start > stamp(r["issued_at_utc"])
                    and start < end
                    and bar.volume > 0
                    and px > 0
                ):
                    qty = min(
                        d["quantity"],
                        math.floor(
                            min(cash, rule.allocation * 10000) / (px * (1 + rule.cost))
                        ),
                    )
                if qty > 0:
                    basis = px
                    cash -= qty * px * (1 + rule.cost)
                    events.append(
                        dict(
                            id="entry:" + r["forecast_id"],
                            kind="buy",
                            name="Simulated buy to open",
                            time=t.timestamp(),
                            detail=f"{qty} SPY at {px:.4f} plus costs · planned {start.isoformat()}",
                        )
                    )
                else:
                    order = None
                    events.append(
                        dict(
                            id="reject:" + r["forecast_id"],
                            kind="abstain",
                            name="No simulated fill",
                            time=t.timestamp(),
                            detail="Missing eligible execution or insufficient capital",
                        )
                    )
            exit_at = sell_at or end
            if qty and t >= exit_at:
                if t != exit_at or bar.volume <= 0 or not bar.close > 0:
                    raise ValueError("Missing liquid maturity mark. No exit assumed.")
                cash += qty * bar.close * (1 - rule.cost)
                events.append(
                    dict(
                        id="exit:" + r["forecast_id"],
                        kind="sell",
                        name="Simulated sell to close",
                        time=t.timestamp(),
                        detail=("Position rule" if sell_at else "Timed exit")
                        + f" · {qty} SPY at {bar.close:.4f} less costs",
                    )
                )
                qty = 0
                sell_at = None
                order = None
                last = None
        if manage and qty and sell_at is None and t in by_time:
            current = by_time[t]
            action = equity(current, position=qty, basis=basis, cash=cash)
            if show_all or action["signal"] != last:
                events.append(event(current, action))
            last = action["signal"]
            if action["generated"]:
                sell_at = min(t + STEP, end)
        if t in by_time and order is None:
            r = by_time[t]
            d = equity(r, cash=cash)
            if show_all or d["signal"] != last:
                events.append(event(r, d))
            last = d["signal"]
            if d["generated"]:
                order = (r, d)
        history.append(dict(time=t, equity=cash + qty * bar.close, shares=qty))
    return events, history


def recorded_events(rows, show_all):
    last = {}
    markers = []
    for r in rows:
        for i, d in enumerate([r["decision"], *r.get("options", [])]):
            key = "equity" if i == 0 else d["signal"]
            status = (d["signal"], d["status"], d["generated"])
            changed = last.get(key) != status
            last[key] = status
            if not show_all and (not changed or (i and not d["generated"])):
                continue
            mark = event(r, d)
            if not d["generated"] and d["signal"] not in (
                "NO_TRADE",
                "HOLD",
                "ABSTAIN",
            ):
                mark.update(name="Withheld · " + d["signal"], kind="abstain")
            markers.append(mark)
    return markers


def render_forward(root, raw):
    from .tv_replay import grid, view, recorded_steps, _transport
    from .tv_chart import render
    from time import monotonic

    actual = (
        st.radio(
            "Forward source",
            ["Recorded issues", "Reconstructed walk-forward"],
            horizontal=True,
        )
        == "Recorded issues"
    )
    horizon = st.selectbox("Forecast horizon", list(HORIZONS), format_func=HORIZONS.get)
    if actual:
        days = sorted(
            {p.parent.name for p in (root / "forward_issues").glob("*/*.json")}
        )
        st.caption(
            "Recorded shadow issues · archived opportunities only. No hypothetical fills are added to this stream."
        )
    else:
        table = source(root)
        days = sorted(table.loc[table.horizon == horizon, "session"].unique())
        st.caption(
            "RECONSTRUCTED · rolling out-of-sample fits · $10,000 independent session · next mark entry, scheduled maturity exit, 3 bp each way. No historical option books assumed."
        )
    if not days:
        st.info(
            "No eligible issues in this archive. Switch source to inspect another study."
        )
        return
    day = st.selectbox("Issue session", days[::-1])
    times = grid(day)
    if horizon == "next":
        end = expected(times[-2], horizon)
        times = times.append(grid(str(end.date())))
    if actual:
        now = pd.Timestamp.now(tz="UTC")
        steps = recorded_steps(root, day, times[times <= now], now)
        stamps = [
            stamp(r["issued_at_utc"])
            for r in records(root, now)
            if r["target_date"] == day and r["horizon"] == horizon
        ]
        steps = [
            (bar, max([clock] + [s for s in stamps if bar <= s < bar + STEP]))
            for bar, clock in steps
        ]
    else:
        steps = [(t, t) for t in times]
    if not steps:
        return
    show_all = st.checkbox("Show every forecast and decision")
    manage = not actual and st.checkbox(
        "Simulate position decisions",
        help="Evaluate open SPY positions on later forecasts. Sell on the next completed mark or at scheduled maturity, whichever comes first.",
    )
    speed = st.select_slider(
        "Playback speed", options=[1, 5, 10, 25, 50, 100], value=100
    )
    state = st.session_state
    identity = f"forward-{actual}-{day}-{horizon}"
    if state.get("tvr_identity") != identity:
        state.update(
            tvr_identity=identity, tvr_index=0, tvr_playing=False, tvr_tick=monotonic()
        )
    period = 300 / speed

    @st.fragment(run_every=period if state.tvr_playing else None)
    def player():
        if state.tvr_playing and monotonic() - state.tvr_tick >= period * 0.95:
            state.tvr_index += 1
            state.tvr_tick = monotonic()
        i = max(0, min(state.tvr_index, len(steps) - 1))
        state.tvr_index = i
        done = i == len(steps) - 1
        if done and state.tvr_playing:
            state.tvr_playing = False
            st.rerun()
        playing = state.tvr_playing
        for col, action, disabled in zip(
            st.columns(7),
            ["Play", "Pause", "Resume", "Restart", "Previous", "Next", "End"],
            [
                playing or done,
                not playing,
                playing or done,
                i == 0 and not playing,
                i == 0,
                done,
                done,
            ],
        ):
            if col.button(
                action, disabled=disabled, key="forward_" + action, width="stretch"
            ):
                _transport(action)
                if action == "End":
                    state.tvr_index = len(steps) - 1
                st.rerun()
        _, clock = steps[i]
        st.progress(
            (i + 1) / len(steps),
            text=f"{clock.tz_convert(ET):%b %d %H:%M:%S %Z} · {i + 1} / {len(steps)}",
        )
        frame = (
            (bars(root, 5, as_of=clock) if actual else raw).loc[times[0] : clock].copy()
        )
        if frame.empty:
            st.info("Awaiting first bar.")
            return
        if actual:
            rows = [
                r
                for r in records(root, clock)
                if r["target_date"] == day and r["horizon"] == horizon
            ]
            events = recorded_events(rows, show_all)
        else:
            if not times[: i + 1].equals(frame.index):
                st.warning("Incomplete study prefix. Execution suspended.")
                return
            frame["available"] = frame.index
            rows = historical(table, frame, day, horizon, clock)
            events, history = simulate(rows, frame, clock, show_all, manage)
        payload, _, _ = view((frame, [], [], "prior"), day, "5m", [], identity)
        allowed = transitions(rows)
        add_forecasts(payload, rows, markers=False)
        add_forecasts(
            payload,
            [r for r in rows if show_all or r["forecast_id"] in allowed],
            probability=False,
        )
        payload["events"].extend(events)
        picked = render(payload, key="forward_replay")
        st.caption(
            f"{len(rows)} forecasts · {sum(r.get('outcome') is not None for r in rows)} mature · {len(events)} research and fill markers"
        )
        if not actual:
            st.metric(
                "Reconstructed net P&L",
                f"${history[-1]['equity'] - 10000:+,.2f}",
                help="Marks include incurred costs and open exposure.",
            )
            st.line_chart(pd.DataFrame(history).set_index("time").equity, height=145)
        if rows:
            r = next(
                (
                    r
                    for r in rows
                    if r["forecast_id"] == picked or r["forecast_id"] in (picked or "")
                ),
                rows[-1],
            )
            st.json(r, expanded=False)

    player()
