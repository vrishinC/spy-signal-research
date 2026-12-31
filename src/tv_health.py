"""Local monitoring from recorded evidence. No provider probes or service controls."""

from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
from time import perf_counter

import pandas as pd
import streamlit as st

from .providers.base_provider import now, stamp
from .tv_data import ET
from . import tv_reliability

UNKNOWN = "—"


def read(path, default=None):
    try:
        return json.loads(path.read_text())
    except (ValueError, OSError):
        return {} if default is None else default


def _time(value):
    if value is not None:
        try:
            return stamp(value)
        except (TypeError, ValueError):
            pass
    return None


def _format(value, utc=False):
    t = _time(value)
    if t is None:
        return UNKNOWN
    return t.isoformat() if utc else t.tz_convert(ET).strftime("%b %d · %H:%M:%S %Z")


def _age(t, as_of):
    if t is None:
        return UNKNOWN
    seconds = (as_of - t).total_seconds()
    if seconds < 0:
        return "Future timestamp"
    if seconds < 60:
        return f"{seconds:.0f} s"
    if seconds < 3600:
        return f"{seconds / 60:.0f} min"
    if seconds < 86400:
        return f"{seconds / 3600:.1f} h"
    return f"{seconds / 86400:.1f} d"


def _sql(path, query):
    with closing(
        sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.15)
    ) as db:
        return db.execute(query).fetchone()[0]


def _latest(root, glob, key):
    paths = sorted(root.glob(glob), reverse=True)
    return _time(read(paths[0]).get(key)) if paths else None


def _errors(values):
    # Expose only known error categories, never raw provider messages or credentials.
    patterns = [
        ("authorization", "MCP connection or authorization"),
        ("rate limit", "Rate limit"),
        ("missing", "Missing data"),
        ("incomplete", "Incomplete data"),
        ("unavailable", "Unavailable"),
        ("timeout", "Timeout"),
        ("invalid", "Invalid input"),
        ("book", "Book validation"),
        ("rejected", "Validation rejected"),
        ("stale", "Stale data"),
        ("provider", "Provider failure"),
    ]
    return [
        next(
            (label for key, label in patterns if key in str(x).lower()),
            "Unclassified failure",
        )
        for x in values
    ]


def _stages(root):
    latest: dict[str, dict] = {}
    success: dict[str, pd.Timestamp | None] = {}
    attempts = sorted((root / "operations/cycles").glob("*/*.json"), reverse=True)[:300]
    for path in attempts:
        record = read(path)
        for name, s in record.get("stages", {}).items():
            latest.setdefault(name, s)
            if s.get("status") == "COMPLETED":
                success.setdefault(name, _time(s.get("end")))
    return latest, success


def components(root, as_of):
    root = Path(root)
    ops = root / "operations"
    snapshot = read(root / "latest.json")
    collector = read(ops / "collector.json")
    scheduler = read(ops / "status.json")
    alerts = read(root / "alerts/inbox.json")
    stage, ok = _stages(root)
    rows = []

    def add(
        name,
        state,
        success=None,
        attempt=None,
        elapsed=None,
        freshness=None,
        errors=None,
        due=None,
        detail=None,
    ):
        rows.append(
            {
                "Component": name,
                "Recorded state": state,
                "Last success": success,
                "Last attempt": attempt,
                "Time (ms)": elapsed,
                "Data age": _age(_time(freshness), as_of),
                "Errors": len(errors) if errors is not None else None,
                "Current issue": ", ".join(dict.fromkeys(errors or [])) or UNKNOWN,
                "Next check": due,
                "Evidence": detail or UNKNOWN,
            }
        )

    retrieved = _time(snapshot.get("retrieved"))
    next_check = _time(collector.get("next_check"))
    tick = _time(scheduler.get("at"))
    cadence = tick.floor("5min") + pd.Timedelta("5min 10s") if tick else None
    if cadence and cadence < as_of:
        cadence = None
    for p, title in [("nexustrade", "NexusTrade MCP"), ("robinhood", "Robinhood MCP")]:
        meta = snapshot.get("providers", {}).get(p)
        errors = _errors(meta.get("errors", [])) if meta else None
        receipts = [
            t
            for x in snapshot.get("rows", [])
            if x.get("provider") == p and (t := _time(x.get("retrieved"))) is not None
        ]
        latest = max(receipts, default=None)
        status = (
            "Partial"
            if errors and latest
            else "Failed"
            if errors
            else "Data received"
            if latest
            else "Unknown"
        )
        add(
            title,
            status,
            latest,
            retrieved,
            freshness=latest,
            errors=errors,
            detail="Provider records in latest collector snapshot",
        )
    web = root / "tradingview/events.sqlite"
    if web.exists():
        try:
            last = _sql(web, "SELECT max(received_utc) FROM events")
            add(
                "TradingView webhook",
                "Receipt archived" if last else "No receipts",
                last,
                freshness=last,
                detail="Listener status unverified",
            )
        except sqlite3.Error:
            add("TradingView webhook", "Read failed", errors=["Inbox inaccessible"])
    else:
        add("TradingView webhook", "Unverified", detail="No local event database")

    checked = _time(collector.get("checked") or collector.get("at"))
    error = (
        _errors([collector["error"]])
        if collector.get("error")
        else []
        if collector
        else None
    )
    status = (
        "Failed"
        if error
        else "Check overdue"
        if next_check and next_check < as_of
        else collector.get("state", "Unknown").capitalize()
    )
    add(
        "Market data collector",
        status,
        retrieved,
        checked,
        freshness=retrieved,
        errors=error,
        due=next_check,
        detail="Collection receipt and worker heartbeat",
    )
    errors = _errors(scheduler["errors"]) if "errors" in scheduler else None
    stale = tick and as_of - tick > pd.Timedelta("6min")
    add(
        "Scheduler",
        "Heartbeat overdue"
        if stale
        else "Issues"
        if errors
        else "Tick recorded"
        if tick
        else "Unknown",
        tick if errors == [] else None,
        tick,
        freshness=tick,
        errors=errors,
        due=cadence,
        detail="Next check estimated from five-minute loop",
    )

    def engine(title, key, prior=None):
        item = stage.get(key, {})
        failure = item.get("status") == "FAILED"
        state = (
            "Failed"
            if failure
            else item.get("status", "Forecast archived" if prior else "Unmeasured")
        )
        evidence = ok.get(key) or prior
        add(
            title,
            state,
            evidence,
            item.get("start"),
            item.get("milliseconds"),
            evidence,
            _errors([item.get("error")]) if failure else [] if item else None,
            detail="Execution journal · " + key
            if item
            else "Recorded forecast"
            if prior
            else "No separate stage measurement",
        )

    engine("Technical indicators", "Technical indicators")
    engine(
        "Chart patterns",
        "Chart patterns"
        if "Chart patterns" in stage
        else "Technical indicators"
        if "including patterns"
        in stage.get("Technical indicators", {}).get("source", "")
        else "Chart patterns",
    )
    engine("Options features", "Options features")
    issued = max(
        (
            t
            for t in [
                _latest(root, "intraday/*/*.json", "issued_at_utc"),
                _latest(root, "shadow/*/*.json", "issued_at_utc"),
            ]
            if t
        ),
        default=None,
    )
    engine("ML inference", "ML inference", issued)
    audit = root.parents[1] / "reports/MODEL_VALIDATION_REPORT.md"
    add(
        "Independent validation",
        "Report available" if audit.is_file() else "Unverified",
        detail="Historical report only" if audit.is_file() else None,
    )

    db = root / "paper.sqlite"
    begin = perf_counter()
    last = None
    if db.exists():
        try:
            last = _sql(db, "SELECT max(at) FROM ticks")
            add(
                "Paper database",
                "Readable",
                as_of,
                as_of,
                round((perf_counter() - begin) * 1000, 2),
                last,
                [],
                detail="Read-only latest tick query",
            )
        except sqlite3.Error:
            add(
                "Paper database",
                "Failed",
                attempt=as_of,
                errors=["Ledger inaccessible"],
            )
    else:
        add("Paper database", "Absent")
    state = (
        "Halted"
        if (root / "HALT").is_file() or scheduler.get("paper_halt")
        else "Disabled"
        if scheduler.get("paper") is False
        else "Tick archived"
        if last
        else "No recorded tick"
    )
    add(
        "Paper simulator",
        state,
        last,
        stage.get("Simulated decision", {}).get("start"),
        stage.get("Simulated decision", {}).get("milliseconds"),
        last,
        detail="Last valuation time · "
        + str(scheduler.get("paper_ledger", "No reconciliation status")),
    )
    poll = alerts.get("checked_at")
    add(
        "Alert system",
        "Polled" if poll else "Unknown",
        poll,
        poll,
        freshness=poll,
        detail=f"{len(alerts.get('active', []))} active conditions" if poll else None,
    )
    add(
        "Dashboard",
        "Rendering",
        attempt=as_of,
        detail="Current session · browser completion unmeasured",
    )
    return rows


def render_health(root):
    root = Path(root)
    t = now()
    rows = components(root, t)
    st.caption(
        f"Evidence at {_format(t)} · Health is inferred from local records. No provider requests are made."
    )
    tv_reliability.render(root)
    st.subheader("Component health")
    st.caption(
        "Last observed state only. A dash means no measurement. Error counts cover the latest recorded attempt. Data age measures time since receipt, check or mark. Journal lookback is 300 cycles."
    )
    use_utc = st.checkbox("UTC diagnostics", key="health_utc")
    data = pd.DataFrame(rows)
    for c in ["Last success", "Last attempt", "Next check"]:
        data[c] = data[c].map(lambda v: _format(v, use_utc))
    st.dataframe(data, hide_index=True, width="stretch", height=540)
    st.download_button(
        "Export component health",
        data.to_csv(index=False),
        "component_health.csv",
        "text/csv",
    )
    with st.expander("Open alerts and failures"):
        from .monitor_alerts import MESSAGES

        issues = read(root / "alerts/inbox.json").get("active", [])
        for k in issues:
            st.warning(MESSAGES.get(k, "Unclassified alert"))
        failures = data[data["Current issue"] != UNKNOWN][
            ["Component", "Current issue", "Last attempt"]
        ]
        if not failures.empty:
            st.dataframe(failures, hide_index=True)
        elif not issues:
            st.caption("No failure details recorded.")


def _join(items):
    if not isinstance(items, list):
        return str(items or UNKNOWN)
    return " · ".join(map(str, items)) or UNKNOWN


def agent_records(root):
    state = Path(root).parents[1] / ".agent_state"
    tasks = read(state / "tasks.json", [])
    if not isinstance(tasks, list):
        return []
    rows = []
    for task in tasks:
        if not isinstance(task, dict) or not re.fullmatch(
            "[A-Za-z0-9_-]+", str(task.get("id", ""))
        ):
            continue
        handoff = state / "handoffs" / (task["id"] + ".md")
        rows.append(
            {
                "Task": task["id"],
                "Role": str(task.get("agent", UNKNOWN)).replace("_", " ").title(),
                "Status": task.get("status", UNKNOWN),
                "Assignment": task.get("description", UNKNOWN),
                "Activity": task.get("activity", UNKNOWN),
                "Last execution": _format(task.get("last_execution")),
                "Updated": _format(task.get("last_updated")),
                "Tests": _join(task.get("tests")),
                "Depends on": _join(task.get("dependencies")),
                "Blockers": _join(task.get("blockers")),
                "Handoff": "Available" if handoff.is_file() else UNKNOWN,
            }
        )
    return rows


def render_agents(root):
    root = Path(root)
    rows = agent_records(root)
    st.caption(
        "Development assignments from the local registry · Status reflects the last recorded update. Agents do not run as continuous market services."
    )
    if not rows:
        st.info(
            "No local task registry is available. Live agent activity cannot be established."
        )
        return
    rows = pd.DataFrame(rows)
    series = rows.Task.str.startswith("TV")
    if (
        series.any()
        and st.radio(
            "Project phase", ["TradingView", "All assignments"], horizontal=True
        )
        == "TradingView"
    ):
        rows = rows[series]
    cols = st.columns(4)
    for col, label, n in zip(
        cols,
        ["Assignments", "Completed", "In progress", "Blocked or failed"],
        [
            len(rows),
            rows.Status.eq("COMPLETED").sum(),
            rows.Status.eq("IN_PROGRESS").sum(),
            rows.Status.isin(["BLOCKED", "FAILED"]).sum(),
        ],
    ):
        col.metric(label, int(n))
    st.caption(
        "Times are Eastern. Missing execution, test and blocker details appear as a dash."
    )
    st.dataframe(
        rows,
        hide_index=True,
        width="stretch",
        column_config={"Assignment": st.column_config.TextColumn(width="large")},
    )
    st.download_button(
        "Export assignments", rows.to_csv(index=False), "agent_tasks.csv", "text/csv"
    )
    st.subheader("Execution evidence")
    key = st.selectbox(
        "Assignment",
        rows.Task.tolist(),
        format_func=lambda k: f"{k} · {rows.loc[rows.Task == k, 'Assignment'].iloc[0]}",
    )
    row = rows[rows.Task == key].iloc[0]
    st.write("Test evidence", row.Tests)
    st.write("Dependencies", row["Depends on"])
    st.write("Outstanding blockers", row.Blockers)
    handoff = root.parents[1] / ".agent_state" / "handoffs" / (key + ".md")
    if handoff.is_file():
        st.text(handoff.read_text())
    else:
        st.info("No separate handoff has been recorded for this task.")
    audit = root.parents[1] / "reports/AGENT_EXECUTION_REPORT.md"
    if audit.exists():
        with st.expander("Archived engineering execution report"):
            st.markdown(audit.read_text())
