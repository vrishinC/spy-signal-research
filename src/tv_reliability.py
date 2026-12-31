"""Read-only comparison of exchange slots, scheduler events and immutable forecasts."""

from collections import defaultdict
from datetime import date
import json
from pathlib import Path

import pandas as pd
import pandas_market_calendars as mcal

from .providers.base_provider import stamp, now

ET = "America/New_York"
BAR = pd.Timedelta("5min")
CAUSES = {
    "Computer sleep",
    "Restart window",
    "Collector downtime",
    "Scheduler failure",
    "Missing market data",
    "Invalid observations",
    "Provider outage",
    "MCP disconnection",
    "API rate limit",
    "Timestamp inconsistency",
    "Unknown",
}


def _read(path, fallback=None):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return fallback


def _spans(root, day):
    control = root / "operations" / "power_events" / f"{day}.json"
    data = _read(control)
    # Only attribute local machine evidence to its own registered runtime.
    if data is None:
        state = Path(__file__).resolve().parents[1] / ".agent_state"
        managed = _read(state / "managed.json", {})
        if (
            isinstance(managed, dict)
            and managed.get("runtime")
            and (Path(managed["runtime"]) / "data/market_research").resolve()
            == root.resolve()
        ):
            data = _read(state / "validation_results" / f"tv_power_{day}.json")
    for row in data if isinstance(data, list) else []:
        try:
            if row["cause"] in CAUSES:
                yield stamp(row["start"]), stamp(row["end"]), row["cause"]
        except (ValueError, TypeError, KeyError):
            continue


def _events(root, opened, closed, until):
    groups = defaultdict(list)
    for path in (root / "operations").glob("events.log*"):
        try:
            with path.open(errors="replace") as stream:
                for line in stream:
                    try:
                        event = json.loads(line)
                        t = stamp(event["at"])
                        if opened < t < closed and t <= until:
                            groups[t.floor("5min")].append(event)
                    except (KeyError, TypeError, ValueError):
                        continue
        except OSError:
            continue
    return groups


def _cause(events, slot, spans):
    errors = " ".join(str(e.get("errors", [])) for e in events).lower()
    for token, cause in (
        ("rate limit or timeout", "Unknown"),
        ("rate limit", "API rate limit"),
        ("connection or authorization", "Unknown"),
        ("mcp disconnect", "MCP disconnection"),
        ("provider outage", "Provider outage"),
        ("collector down", "Collector downtime"),
        ("scheduler failure", "Scheduler failure"),
        ("no observations", "Missing market data"),
        ("missing completed intraday", "Missing market data"),
        ("off-grid bar", "Timestamp inconsistency"),
        ("timestamp", "Timestamp inconsistency"),
        ("invalid response", "Invalid observations"),
        ("duplicate bar", "Invalid observations"),
    ):
        if token in errors:
            return cause
    if not events:
        # The previous scheduler targeted the fifth minute plus ten seconds.
        for start, end, cause in spans:
            if start <= slot + pd.Timedelta("10s") < end:
                return cause
    return "Unknown"


def _check(record, slot):
    try:
        cutoff = stamp(record["cutoff"])
        issued = stamp(record["issued_at_utc"])
        if (
            stamp(record["bar_end"]) != slot
            or record["target_date"] != slot.date().isoformat()
            or not slot <= cutoff <= issued < slot + BAR
        ):
            return "Timestamp inconsistency"
        p = record["probability_up"]
        if type(p) not in (float, int) or not 0 <= p <= 1 or not record["forecast_id"]:
            return "Invalid observations"
    except (KeyError, ValueError, TypeError):
        return "Invalid observations"
    return None


def _paper(record, receipt, lag):
    decision = record.get("paper")
    if not isinstance(decision, str):
        return "No record"
    if not decision.startswith("Abstained"):
        return "Evaluated"
    if decision == "Abstained. Delayed or empty bar.":
        reasons = ["delayed"] if lag > 120 else []
        try:
            if _read(receipt)["rows"][-1]["values"]["volume"] < 1:
                reasons.append("empty")
        except (ValueError, KeyError, IndexError, TypeError):
            reasons.append("volume unknown")
        if reasons:
            return "Abstained · " + ", ".join(reasons)
    return "Abstained · unspecified"


def timeline(root, day, *, as_of=None):
    """One row per completed five-minute bar before close. Pending slots stay separate."""
    root = Path(root)
    day = date.fromisoformat(str(day)[:10]).isoformat()
    schedule = mcal.get_calendar("NYSE").schedule(day, day)
    if schedule.empty:
        return []
    session = schedule.iloc[0]
    opened, closed = session.market_open, session.market_close
    until = stamp(as_of) if as_of is not None else now()
    groups = _events(root, opened, closed, until)
    spans = list(_spans(root, day))
    rows = []
    for slot in pd.date_range(opened + BAR, closed, freq="5min", inclusive="left"):
        name = slot.strftime("%H%M") + ".json"
        path = root / "intraday" / day / name
        record = _read(path) if slot <= until else None
        events = groups[slot]
        processing = any(
            "intraday" in e.get("tasks", []) or e.get("intraday") for e in events
        )
        status, cause, paper, issued, lag = "Pending", "", "—", None, None
        due = slot + BAR <= until
        if isinstance(record, dict) and record.get("issued_at_utc"):
            try:
                if stamp(record["issued_at_utc"]) > until:
                    record = None
            except (ValueError, TypeError):
                pass
        if record is not None:
            if isinstance(record, dict) and record.get("abstained") is True:
                status, processing = "Forecast abstention", True
            else:
                issue = _check(record, slot)
                if issue:
                    status, cause = "Invalid", issue
                else:
                    status, processing = "Saved", True
                    issued = stamp(record["issued_at_utc"]).isoformat()
                    lag = (stamp(record["cutoff"]) - slot).total_seconds()
                    paper = _paper(record, root / "bar_receipts" / day / name, lag)
        elif due:
            if path.exists() and _read(path) is None:
                status, cause = "Invalid", "Invalid observations"
            else:
                status = "Attempt failed" if processing else "No execution recorded"
                cause = _cause(events, slot, spans)
        rows.append(
            dict(
                slot_utc=slot.isoformat(),
                slot_et=slot.tz_convert(ET).strftime("%H:%M"),
                due=due,
                processed=processing,
                forecast=status,
                cause=cause,
                issued_utc=issued,
                lag_seconds=lag,
                paper=paper,
                paper_abstained=paper.startswith("Abstained"),
                ticks=len(events),
            )
        )
    return rows


def render(root):
    import streamlit as st
    import plotly.graph_objects as go

    st.subheader("Forecast reliability")
    root = Path(root)
    today = now().tz_convert(ET)
    dates = [p.name for p in (root / "intraday").glob("????-??-??") if p.is_dir()]
    if today.hour >= 9:
        dates.append(str(today.date()))
    selected = st.date_input(
        "Exchange session",
        value=date.fromisoformat(max(dates)) if dates else today.date(),
        max_value=today.date(),
        key="tv_reliability_session",
    )
    if not selected:
        return
    rows = timeline(root, selected)
    if not rows:
        st.info("No NYSE session on this date.")
        return
    due = [r for r in rows if r["due"]]
    n = len(due)
    processed = sum(r["processed"] for r in due)
    saved = sum(r["forecast"] == "Saved" for r in due)
    cols = st.columns(4)
    cols[0].metric("Processing", f"{processed / n:.1%}" if n else "—")
    cols[1].metric("Valid forecasts", f"{saved} / {n}")
    cols[2].metric("No execution recorded", n - processed)
    cols[3].metric("Paper abstentions", sum(r["paper_abstained"] for r in due))
    st.caption(
        "99% processing target · Only elapsed windows count. A paper abstention can accompany a saved forecast. An evaluated paper signal need not produce a fill."
    )
    fig = go.Figure()
    palette = {
        "Saved": "#238675",
        "Forecast abstention": "#b77a1b",
        "Pending": "#90a1b4",
        "Invalid": "#b73648",
        "Attempt failed": "#c35642",
        "No execution recorded": "#b73648",
        "Evaluated": "#387abe",
        "Abstained": "#b77a1b",
        "No record": "#90a1b4",
    }
    categories = defaultdict(list)
    for r in rows:
        categories[r["forecast"]].append(("Forecast", r))
        if r["paper"] != "—":
            categories[r["paper"].split(" · ")[0]].append(("Paper", r))
    for label, group in categories.items():
        fig.add_trace(
            go.Scatter(
                x=[r["slot_et"] for _, r in group],
                y=[y for y, _ in group],
                mode="markers",
                name=label,
                marker=dict(color=palette[label], symbol="square", size=10),
                text=[
                    f"{r['slot_utc']}<br>{r['forecast']} · {r['cause']}<br>Paper · {r['paper']}"
                    for _, r in group
                ],
                hovertemplate="%{x} ET<br>%{text}<extra></extra>",
            )
        )
    fig.update_xaxes(
        type="category",
        categoryorder="array",
        categoryarray=[r["slot_et"] for r in rows],
        dtick=6,
        title="Bar close · New York",
    )
    fig.update_layout(
        height=255,
        margin=dict(l=8, r=8, t=10, b=8),
        legend=dict(orientation="h", y=-0.42),
    )
    st.plotly_chart(fig, width="stretch", key="tv_reliability_chart")
    st.caption(
        f"{sum(r['forecast'] == 'Forecast abstention' for r in due)} forecast abstentions · {sum(r['forecast'] in ('Invalid', 'Attempt failed') for r in due)} failures or invalid records. Missing execution evidence can reflect log retention."
    )
    with st.expander("Interval evidence · UTC diagnostics"):
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
