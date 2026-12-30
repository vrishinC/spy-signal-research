"""Read-only research and operations views. No calls to data providers."""

import json

import pandas as pd
import plotly.express as px
import streamlit as st

from .providers.base_provider import now, stamp
from .research_forecast import ROOT


def load(path):
    return json.loads(path.read_text()) if path.is_file() else {}


def records(root, pattern):
    return [load(path) for path in sorted(root.glob(pattern))]


def table(rows):
    if rows:
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
    else:
        st.info("No records available.")


def forecast_card(row):
    st.subheader(
        f"{row.get('target_date', 'Session unavailable')}  ·  {row.get('model', 'Model unavailable')}"
    )
    label = (
        "Static historical prior"
        if row.get("model_is_constant_prior")
        else row.get("validation", "Validation unavailable")
    )
    st.caption(
        f"{label}  /  {row.get('horizon', 'Horizon unavailable')}  /  {row.get('status', 'Status unavailable')}"
    )
    p = row.get("probability_up")
    b = row.get(
        "baseline_probability", p if row.get("model_is_constant_prior") else None
    )
    if row.get("abstained"):
        st.warning("Abstained. " + row.get("reason", "No eligible forecast."))
    elif p is not None and 0 <= p <= 1:
        a, c, d = st.columns(3)
        a.metric(
            "Up",
            f"{p:.2%}",
            delta=f"{100 * (p - b):+.2f} pp vs baseline" if b is not None else None,
            delta_color="off",
        )
        c.metric("Down or flat", f"{1 - p:.2%}")
        d.metric("Historical baseline", f"{b:.2%}" if b is not None else "Unavailable")
    else:
        st.warning("No valid probability recorded.")
    if row.get("prospective_eligible") is False:
        st.warning(
            "Excluded from prospective results. "
            + " ".join(row.get("eligibility_notes", []))
        )
    when = row.get("issued_at_utc") or row.get("as_of")
    version = (
        row.get("experiment_id") or row.get("model_version") or row.get("model_sha256")
    )
    info = {
        "Issued (UTC)": when,
        "Cutoff": row.get("cutoff"),
        "Version": version,
        "Input session": row.get("feature_date"),
        "Market regime": ", ".join(row.get("regimes", [])) or None,
        "Data at issue": row.get("data_quality"),
        "Input close or bar end": row.get("input_session_close_utc")
        or row.get("bar_end"),
        "Abstained": row.get("abstained"),
    }
    input_at = info["Input close or bar end"]
    if input_at and when:
        minutes = (stamp(when) - stamp(input_at)).total_seconds() / 60
        info["Input age at issue"] = (
            f"{minutes:.1f} min" if minutes >= 0 else "Invalid timing"
        )
    if when:
        age = (now() - stamp(when)).total_seconds() / 60
        info["Record age"] = f"{age:.0f} min" if age >= 0 else "Future timestamp"
    table(
        [
            {"Field": k, "Recorded value": str(v) if v is not None else "Unavailable"}
            for k, v in info.items()
        ]
    )
    effects = row.get("contributions_log_odds", {}) or row.get("sensitivity", {})
    if effects:
        st.caption(
            "Contribution to log odds"
            if row.get("contributions_log_odds")
            else "Probability sensitivity"
        )
        s = pd.Series(effects)
        st.bar_chart(s.reindex(s.abs().nlargest(10).index), horizontal=True)
    elif row.get("model_is_constant_prior"):
        st.caption("The frozen prior uses no market features.")
    else:
        st.caption("No feature contributions were recorded.")
    for warning in row.get("warnings", []):
        st.warning(str(warning))
    with st.expander("Forecast record"):
        st.json(row)


def overview(root, report):
    st.caption("Local research workspace  /  SPY  /  No brokerage execution")
    prior = (
        load(ROOT / "models/spy_daily_prior.json")
        .get("probability_model", {})
        .get("constant")
    )
    shadow = records(root, "shadow/*/*.json")
    scored = records(root, "shadow_outcomes/*/*.json")
    ids = {r["forecast_id"] for r in shadow if r.get("prospective_eligible") is True}
    active = load(root / "alerts/inbox.json").get("active")
    columns = st.columns(4)
    columns[0].metric(
        "Frozen prior · up", f"{prior:.2%}" if prior is not None else "Unavailable"
    )
    columns[1].metric("Shadow forecasts", len(shadow))
    columns[2].metric(
        "Eligible outcomes",
        sum(x.get("eligible") is True and x["forecast_id"] in ids for x in scored),
    )
    columns[3].metric(
        "Active alerts", len(active) if active is not None else "Unchecked"
    )
    if report:
        st.subheader("Market snapshot")
        st.write(
            f"Collected {report['retrieved']} • Expected session {report['expected']}"
        )
        if (now() - stamp(report["retrieved"])).total_seconds() > 120:
            st.warning("Saved snapshot. Current quote freshness is unverified.")
        provider_table(report)
    else:
        st.info(
            "Market snapshot unavailable. Historical research and local reports remain accessible."
        )
    abstentions = records(root, "abstentions/*/*.json")
    if abstentions:
        latest = max(abstentions, key=lambda x: x["cutoff"])
        st.warning(
            f"Last abstention for {latest['target_date']} at {latest['cutoff']} • {latest['reason']}"
        )
    status = load(root / "operations/status.json")
    if status and "paper" in status:
        st.subheader("Scheduled research")
        if (now() - stamp(status["at"])).total_seconds() > 660:
            st.warning("Worker heartbeat is overdue. Check System & Alerts.")
        mode = "Shadow and paper" if status["paper"] else "Shadow only"
        st.caption(f"{mode} • Last check {status['at']}")
        slots = status.get("session_coverage")
        if slots:
            st.write(
                f"{slots['session']} • {slots['forecasts']} of {slots['due']} five-minute forecasts saved"
                f" • {slots['paper_abstentions']} paper abstentions"
            )
            if slots["missed"]:
                st.warning(
                    f"{slots['missed']} intervals missed. Check Mac sleep and provider availability. "
                    "Missed forecasts are never backfilled."
                )
        if status.get("paper_halt"):
            st.warning("Paper simulation halt requested.")
        for error in status.get("errors", []):
            st.warning(error)
        if status.get("freeze_start") and not status.get("shadow_frozen"):
            st.write("Daily forecast window opens", status["freeze_start"])
        if status.get("paper_result"):
            st.write(status["paper_result"])
    st.subheader("Latest experimental forecast")
    if shadow:
        forecast_card(max(shadow, key=lambda f: f["issued_at_utc"]))
    else:
        st.info("No shadow forecast has been frozen.")
    st.caption(
        "The historical prior is fixed. Candidate comparisons require matched future sessions."
    )


def provider_table(report):
    st.caption("MCP status at collection. Current connectivity has not been checked.")
    last = {}
    for r in report.get("rows", []):
        if (
            r["kind"] == "equity"
            and r["symbol"] == "SPY"
            and r["precision"] == "session"
        ):
            last[r["provider"]] = max(last.get(r["provider"], ""), r["observed"][:10])
    if any(last.get(k) != report["expected"] for k in report.get("providers", {})):
        st.warning("SPY daily coverage is incomplete for the expected session.")
    table(
        [
            {
                "Provider": k,
                "Last observed SPY session": last.get(k, "Unavailable"),
                "Authorization": v.get("auth", "Unknown"),
                "Successful tools": len(v.get("verified_calls", [])),
                "Request errors": len(v.get("errors", [])),
            }
            for k, v in report.get("providers", {}).items()
        ]
    )


def predictions(root):
    mode = st.radio(
        "Forecast series",
        ["Daily shadow", "Intraday", "Daily baseline", "Abstentions"],
        horizontal=True,
    )
    path = {
        "Daily shadow": "shadow/*/*.json",
        "Intraday": "intraday/*/*.json",
        "Daily baseline": "forecasts/*.json",
        "Abstentions": "abstentions/*/*.json",
    }[mode]
    if mode == "Intraday":
        sessions = sorted(
            {p.parent.name for p in (root / "intraday").glob("*/*.json")}, reverse=True
        )
        if sessions:
            day = st.selectbox("Trading session", sessions)
            path = f"intraday/{day}/*.json"
    rows = records(root, path)
    if not rows:
        st.info("No records for this series.")
        return
    if mode == "Abstentions":
        table(sorted(rows, key=lambda x: x["cutoff"], reverse=True))
        return
    rows.sort(
        key=lambda r: r.get("issued_at_utc") or r.get("as_of") or "", reverse=True
    )
    chosen = st.selectbox(
        "Issued forecast",
        range(len(rows)),
        format_func=lambda i: (
            f"{rows[i].get('issued_at_utc', rows[i].get('as_of', 'Unavailable'))} · {rows[i].get('model', 'Unknown')}"
        ),
    )
    row = rows[chosen]
    forecast_card(row)
    if mode == "Intraday":
        st.caption(
            "Final direction compares the close with the session open. Remaining direction compares the close with the completed bar price."
        )
        matches = [
            x
            for x in records(
                root, "intraday_outcomes/" + row["target_date"] + "/*.json"
            )
            if x["forecast_id"] == row["forecast_id"]
        ]
        table(matches)
    if mode == "Daily shadow":
        ids = {
            r["forecast_id"]
            for r in rows
            if r["experiment_id"] == row["experiment_id"]
            and r.get("prospective_eligible") is True
        }
        eligible = [
            x
            for x in records(root, "shadow_outcomes/*/*.json")
            if x["forecast_id"] in ids and x["eligible"] is True
        ]
        st.subheader("Matched prospective outcomes")
        if eligible:
            scores = (
                pd.DataFrame(eligible)
                .sort_values("observed_at")
                .set_index("observed_at")
            )
            st.caption("Expanding mean log loss by session. Lower is better.")
            st.line_chart(scores[["log_loss", "prior_loss"]].expanding().mean())
            table(eligible)
        else:
            st.info("No eligible outcomes for this model version.")


def market_chart(report):
    from .pattern_research import detection_chart, events
    from .chart_patterns import patterns
    from .market_regimes import regimes
    from .technical_indicators import indicators
    from .research_forecast import prices
    from .providers.base_provider import Unavailable

    rows = [
        x
        for x in report.get("rows", [])
        if x["kind"] == "equity"
        and x["precision"] == "session"
        and x["symbol"] == "SPY"
    ]
    archives = {
        f"Historical ETF archive · {p.parent.name}": p
        for p in sorted((ROOT / "data/research_context").glob("*/SPY.csv"))
    }
    if not rows and not archives:
        st.info("No daily SPY bars available.")
        return
    source = st.selectbox(
        "Historical price source",
        list(archives) + sorted({x["provider"] for x in rows}),
    )
    if source in archives:
        from .data_loader import load_prices

        frame = load_prices(archives[source], calendar="NYSE").tail(340)
        st.caption(
            f"Historical research only • Ended {frame.index[-1].date()} • Split-adjusted prices"
        )
    else:
        try:
            frame = prices(
                [x for x in rows if x["provider"] == source], stamp(report["retrieved"])
            )
        except (Unavailable, ValueError):
            st.warning("Incomplete or ineligible price history. Check Data Quality.")
            return
        st.caption(
            f"Saved at {report['retrieved']} • {len(frame)} completed sessions • Split-adjusted prices"
        )
    flags = events(patterns(frame))[0]
    name = st.selectbox(
        "Pattern at confirmation",
        flags.columns,
        index=list(flags.columns).index("range_breakout"),
    )
    fig = detection_chart(frame, name)
    fig.update_layout(
        height=530,
        xaxis_rangeslider_visible=False,
        legend=dict(orientation="h", y=-0.15),
    )
    st.plotly_chart(fig, width="stretch")
    r = regimes(frame).iloc[-1]
    st.write("Latest regime", ", ".join(r[r == 1].index) or "Unavailable")
    tech = indicators(frame)
    measure = st.selectbox("Technical indicator", tech.columns)
    st.line_chart(tech[[measure]])
    st.dataframe(
        pd.concat([frame, tech, flags[[name]]], axis=1).tail(60).iloc[::-1],
        width="stretch",
    )


def candidates():
    paths = sorted(
        (ROOT / "runs/candidates").glob("*/metrics.csv"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if not paths:
        st.info(
            "No completed candidate experiments available. See Research Library for archived studies."
        )
        return
    run = st.selectbox(
        "Historical experiment", [p.parent for p in paths], format_func=lambda p: p.name
    )
    metrics = pd.read_csv(run / "metrics.csv")
    target = st.selectbox("Prediction target", metrics.target.unique())
    filtered = metrics[metrics.target == target]
    st.caption(
        "Historical evaluation • Lower log loss is better • Compare matched targets only."
    )
    st.dataframe(filtered, hide_index=True, width="stretch")
    st.bar_chart(filtered.set_index("model")["log_loss"], horizontal=True)
    model = st.selectbox("Model", filtered.model.unique())
    for file in ["importance", "predictions"]:
        if (run / (file + ".csv")).exists():
            df = pd.read_csv(run / (file + ".csv"))
            part = df[(df.target == target) & (df.model == model)]
            if part.empty:
                continue
            if file == "importance":
                st.subheader("Mean feature importance across folds")
                st.bar_chart(
                    part.groupby("feature").importance.mean().nlargest(15),
                    horizontal=True,
                )
            else:
                st.subheader("Calibration and rolling accuracy")
                bins = pd.cut(
                    part.probability, [k / 10 for k in range(11)], include_lowest=True
                )
                cal = part.groupby(bins, observed=True).agg(
                    mean_probability=("probability", "mean"),
                    observed_up=("actual", "mean"),
                    sessions=("actual", "size"),
                )
                st.dataframe(cal.reset_index(drop=True), hide_index=True)
                history = part.sort_values("target_date").set_index("target_date")
                st.line_chart(
                    ((history.probability >= 0.5) == history.actual)
                    .rolling(60)
                    .mean()
                    .rename("Accuracy • 60 sessions")
                )


def correlations():
    files = sorted(
        (ROOT / "runs/candidates").glob("*/rolling.csv"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if not files:
        st.info("No rolling correlation study available.")
        return
    run = st.selectbox(
        "Correlation experiment",
        [p.parent for p in files],
        format_func=lambda p: p.name,
    )
    st.caption(
        "Historical associations. Pairwise correlation does not establish causal effects."
    )
    data = pd.read_csv(run / "rolling.csv")
    feature = st.selectbox("Series", data.feature.unique())
    roll = data[data.feature == feature].pivot(
        index="date", columns="window", values="correlation"
    )
    roll.columns = [f"{v} sessions" for v in roll.columns]
    st.line_chart(roll)
    if (run / "heatmap.csv").exists():
        matrix = pd.read_csv(run / "heatmap.csv", index_col=0)
        st.plotly_chart(
            px.imshow(matrix, zmin=-1, zmax=1, color_continuous_scale="RdBu_r"),
            width="stretch",
        )
    if (run / "associations.csv").exists():
        st.dataframe(
            pd.read_csv(run / "associations.csv"), width="stretch", hide_index=True
        )


def library(root):
    reports = sorted((ROOT / "reports").glob("*.md"))
    reports += sorted((ROOT / "docs").glob("*PROTOCOL.md"))
    if reports:
        label = st.selectbox(
            "Research and independent validation",
            reports,
            format_func=lambda p: p.stem.replace("_", " ").title(),
        )
        st.markdown(label.read_text())
    st.subheader("Local experiment history")
    experiments = records(ROOT / "runs", "*/*/experiment.json")
    table(
        [
            {
                k: str(v)
                for k, v in x.items()
                if k
                in (
                    "executed_at",
                    "experiment_id",
                    "model_version",
                    "state",
                    "conclusion",
                    "dataset_id",
                )
            }
            for x in experiments
        ]
    )
    summaries = sorted((root / "reports").glob("*.json"), reverse=True)
    if summaries:
        st.json(
            load(st.selectbox("Daily reports", summaries, format_func=lambda p: p.stem))
        )


def paper(root):
    from .paper import PaperBook
    from dataclasses import asdict
    import sqlite3

    st.caption("Local simulated portfolios • No brokerage routing")
    path = root / "paper.sqlite"
    if not path.is_file():
        st.info(
            "No intraday paper ledger. Completed daily simulation is available on Simulated Portfolio."
        )
        return
    try:
        book = PaperBook(path, readonly=True)
        book.reconcile()
        summary = book.summary()
        curve = pd.DataFrame(book.curve())
        journal = book.journal()
    except (ArithmeticError, sqlite3.Error, ValueError, TypeError, KeyError):
        st.error(
            "The simulated ledger failed verification. Review the saved database before using balances."
        )
        return
    if curve.empty:
        st.info(
            "Paper ledger initialized. Waiting for the first eligible completed bar."
        )
        st.dataframe(
            pd.DataFrame(summary).T[["cash", "equity", "position"]], width="stretch"
        )
        return
    st.write("Last mark", curve["at"].max())
    stopped = [k for k, v in summary.items() if v["halted"]]
    if stopped:
        st.error("Simulation halted for " + ", ".join(stopped))
    st.dataframe(
        pd.DataFrame(summary)
        .T.drop(columns="pending", errors="ignore")
        .infer_objects(),
        width="stretch",
    )
    for field, title in [
        ("equity", "Portfolio equity (USD)"),
        ("drawdown", "Drawdown from peak"),
    ]:
        st.subheader(title)
        st.line_chart(curve.pivot(index="at", columns="strategy", values=field))
    st.subheader("Risk and execution limits")
    st.json(asdict(book.limits))
    st.subheader("Simulated journal")
    table(list(reversed(journal)))


def health(root, report):
    st.subheader("Provider and system checks")
    power = load(root / "operations/power.json")
    if power and not 0 <= (now() - stamp(power["at"])).total_seconds() <= 660:
        st.warning("Idle sleep protection status is overdue.")
    elif power.get("error"):
        st.error("Idle sleep protection failed. Check the managed worker.")
    elif power.get("until"):
        st.write("Idle sleep protection scheduled through", power["until"])
    recovery = load(root / "operations/recovery.json")
    if recovery:
        st.caption(f"Service check at {recovery['at']}")
        if not 0 <= (now() - stamp(recovery["at"])).total_seconds() <= 660:
            st.warning(
                "Service check is overdue or has an invalid timestamp. Check make status."
            )
        elif not recovery.get("healthy"):
            st.warning("Service check incomplete. Review the recorded checks below.")
        elif recovery.get("reboot_verified"):
            st.success("Verified after reboot. Each role has one running process.")
        else:
            st.info("Services verified on the original boot. Awaiting a new boot.")
        with st.expander("Service checks"):
            st.json(recovery.get("checks", {}))
    collector = load(root / "operations/collector.json")
    if collector:
        st.write(
            "Daily collector",
            collector["state"],
            "• Last check",
            collector.get("checked", collector["at"]),
        )
        if collector.get("error"):
            st.warning("Collection error • " + collector["error"])
    status = load(root / "operations/status.json")
    if status:
        st.caption(f"Last scheduler check {status['at']} • Saved status only")
        st.json(status)
    else:
        st.info("No scheduler status recorded.")
    if report:
        st.write("Last snapshot", report["retrieved"])
        provider_table(report)
    else:
        st.info("Collector snapshot unavailable.")
    inbox = load(root / "alerts/inbox.json")
    if inbox:
        st.write("Last alert poll", inbox["checked_at"])
        from .monitor_alerts import MESSAGES

        for key in inbox["active"]:
            st.warning(MESSAGES.get(key, key))
        table(list(reversed(inbox["history"]))[:100])
    else:
        st.info("Alert polling has not recorded a check.")
    tasks = ROOT / ".agent_state/tasks.json"
    st.subheader("Agent tasks")
    if tasks.exists():
        table(
            [
                {
                    k: x.get(k)
                    for k in ("id", "agent", "status", "description", "last_updated")
                }
                for x in load(tasks)
            ]
        )
    else:
        st.info("No local task registry.")
