"""Single-writer scheduler for a local shadow study alongside an existing daily collector."""

import argparse
import fcntl
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import resource
import shutil
import signal
import sqlite3
import threading

import numpy as np
import pandas as pd

from . import shadow, session_signals
from .live import TZ, atomic_json, market_state, next_session
from .monitor_alerts import update
from .providers.base_provider import now, stamp, Unavailable
from .research_forecast import DATA, ROOT, publish

CONTROL = DATA / "operations"
STOP = threading.Event()


def plan(t):
    """Schedule by actual exchange session. Missed live ticks never get replay timestamps."""
    clock = market_state(t)
    today = t.tz_convert(TZ).normalize().tz_localize(None)
    schedule = clock["schedule"]
    tasks = []
    if today in schedule.index:
        session = schedule.loc[today]
        start, end = session.market_open, session.market_close
        minute = pd.Timedelta(minutes=1)
        if start - 60 * minute <= t < end + 31 * minute:
            tasks.append("health")
        if start - 15 * minute <= t < start:
            tasks.append("freeze")
        if start + 5 * minute <= t < end:
            tasks.append("intraday")
        if t >= end:
            tasks.append("reconcile")
        if t >= end + 5 * minute:
            tasks.append("availability")
        if t >= end + 15 * minute:
            tasks.append("evaluate")
        if t >= end + 30 * minute:
            tasks.append("report")
            following = schedule.index[schedule.index > today][0]
            if following.isocalendar().week != today.isocalendar().week:
                tasks.append("weekly")
            if following.month != today.month:
                tasks.append("monthly")
    return tasks, clock


def snapshot(source, root=DATA):
    path = source / "latest.json"
    raw = json.loads(path.read_text())
    if not raw["rows"] or stamp(raw["retrieved"]) > now():
        raise Unavailable("Missing or future collector observation")
    name = raw["snapshot"]
    if not name.isalnum():
        raise ValueError("Bad snapshot key")
    if source.resolve() != root.resolve():
        cached = root / "latest.json"
        if not cached.exists() or json.loads(cached.read_text())["snapshot"] != name:
            publish(root / "snapshots" / (name + ".json"), raw)
            atomic_json(cached, raw)
        for sub in ("forecasts", "outcomes", "simulation_inputs"):
            for file in (source / sub).glob("*.json"):
                if not (root / sub / file.name).exists():
                    publish(root / sub / file.name, json.loads(file.read_text()))
    return raw


def review(root=DATA):
    history = []
    for path in sorted((root / "shadow_outcomes").glob("*/*.json")):
        r = json.loads(path.read_text())
        if r.get("eligible"):
            history.append((path.parent.name, r["log_loss"] - r["prior_loss"]))
    by_version = {}
    for version, delta in history:
        by_version.setdefault(version, []).append(delta)
    diagnostics = {}
    for key, values in by_version.items():
        diagnostics[key] = dict(
            n=len(values),
            mean_loss_difference=float(np.mean(values)),
            drift_warning=bool(
                len(values) >= 60
                and np.mean(values[-20:]) > np.mean(values[-60:-20]) + 0.05
            ),
        )
    return diagnostics


def coverage(t, root=DATA, registry=shadow.REGISTRY):
    """Use consecutive exchange sessions, including misses, to define the denominator."""
    import pandas_market_calendars as mcal

    results = {}
    for registration in registry.glob("*/registration.json"):
        version = registration.parent.name
        start = stamp(json.loads(registration.read_text())["selected_at"])
        if start > t:
            continue
        schedule = mcal.get_calendar("NYSE").schedule(
            start.tz_convert(TZ).date(), t.tz_convert(TZ).date()
        )
        # Both the feature session close and the target open follow registration.
        dates = schedule.index[
            (schedule.market_close.shift() > start) & (schedule.market_open <= t)
        ][:252]
        issued = []
        for day in dates:
            path = root / "shadow" / version / (str(day.date()) + ".json")
            if path.exists():
                record = json.loads(path.read_text())
                if (
                    record["prospective_eligible"]
                    and stamp(record["issued_at_utc"])
                    < schedule.loc[day, "market_open"]
                ):
                    issued.append(record)
        features = pd.DataFrame(
            [row.get("standardized_inputs", {}) for row in issued[-20:]]
        )
        results[version] = dict(
            expected=len(dates),
            eligible=len(issued),
            missed=len(dates) - len(issued),
            coverage=len(issued) / len(dates) if len(dates) else None,
            required=252,
            recent_feature_means=features.mean().to_dict()
            if len(features) >= 20
            else None,
        )
    return results


def summarize(report, root=DATA):
    results = shadow.evaluate_shadow(report, root)
    count = session_signals.settle(report, root)
    diagnostics = review(root)
    ledger = root / "paper.sqlite"
    paper = {}
    if ledger.exists():
        from .paper import PaperBook

        book = PaperBook(ledger, readonly=True)
        book.reconcile()
        paper = book.summary()
    return dict(
        snapshot=report["snapshot"],
        as_of=report["retrieved"],
        expected=report["expected"],
        providers={p: v.get("errors", []) for p, v in report["providers"].items()},
        quality_issues=len(report["quality"]["issues"]),
        shadow_outcomes=len(results),
        eligible=sum(int(r["eligible"]) for r in results),
        intraday_outcomes=count,
        score_diagnostics=diagnostics,
        prospective=coverage(now(), root),
        paper=paper,
    )


def backup(root=DATA):
    destination = ROOT / "runs" / "backups" / now().strftime("%Y%m%dT%H%M%S%fZ")
    destination.mkdir(parents=True)
    for folder in (
        "forecasts",
        "outcomes",
        "shadow",
        "shadow_outcomes",
        "intraday",
        "intraday_outcomes",
        "simulation_inputs",
    ):
        if (root / folder).is_dir():
            shutil.copytree(root / folder, destination / folder)
    if (root / "paper.sqlite").exists():
        with (
            sqlite3.connect(f"file:{root / 'paper.sqlite'}?mode=ro", uri=True) as db,
            sqlite3.connect(destination / "paper.sqlite") as copy,
        ):
            db.backup(copy)
            if copy.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise RuntimeError("Backup integrity check failed")
    return destination


def session_coverage(t, schedule, root):
    """Count only due slots, stopping before the closing auction."""
    day = t.tz_convert(TZ).normalize().tz_localize(None)
    if day not in schedule.index:
        return None
    session = schedule.loc[day]
    bar = pd.Timedelta("5min")
    last = min(t.floor("5min"), session.market_close - bar)
    if last < session.market_open + bar:
        return None
    slots = pd.date_range(session.market_open + bar, last, freq="5min")
    folder = root / "intraday" / str(day.date())
    saved = abstained = 0
    for slot in slots:
        path = folder / (slot.strftime("%H%M") + ".json")
        if path.is_file():
            record = json.loads(path.read_text())
            saved += 1
            abstained += record.get("paper", "").startswith("Abstained")
    return dict(
        session=str(day.date()),
        due=len(slots),
        forecasts=saved,
        missed=len(slots) - saved,
        paper_abstentions=abstained,
    )


def intraday(session, paper):
    from .forward_archive import observe

    decision = session_signals.poll(session, paper, root=DATA)
    return decision, observe(DATA, decision)


def tick(source, paper=False, force=False):
    t = now()
    from .tv_telemetry import stage

    tasks, clock = plan(t)
    try:
        with stage(1, "Collector snapshot") as event:
            report = snapshot(source, root=DATA)
            event["count"] = len(report.get("rows", []))
    except (FileNotFoundError, Unavailable, ValueError, KeyError):
        # The intraday endpoint is independent of the after-close collector.
        if "intraday" in tasks:
            intraday(clock["schedule"].loc[str(t.date())], paper)
        raise
    day = clock["expected_completed"]
    target, opened, _ = next_session(day, t)
    status = dict(
        at=t.isoformat(),
        session=day,
        phase=clock["state"],
        tasks=tasks,
        expected_target=str(target.date()),
        snapshot=report["snapshot"],
        source_time=report["retrieved"],
        paper=paper,
        errors=[],
        pid=os.getpid(),
    )
    signals = {}
    if paper:
        from .paper import PaperBook

        ledger = PaperBook(DATA / "paper.sqlite")
        ledger.reconcile()
        status["paper_ledger"] = "reconciled"
        status["paper_halt"] = (DATA / "HALT").exists()
    if "intraday" in tasks:
        session = clock["schedule"].loc[str(t.date())]
        try:
            decision, result = intraday(session, paper)
            status["intraday"] = decision["forecast_id"]
            status["forward_research"] = result
            if (
                result == "No research bundle"
                and os.getenv("OPTIONSSIGNAL_MANAGED") == "1"
            ):
                status["errors"].append("Missing forward research bundle")
            elif result not in {
                "Already recorded",
                "No research bundle",
            } and not result.endswith(" shadow records"):
                status["errors"].append("Forward research · " + result)
                signals["missing_forecast"] = True
            if decision.get("paper_warning"):
                status["errors"].append(decision["paper_warning"])
            if paper:
                status["paper_result"] = decision.get(
                    "paper", "No paper decision for saved slot"
                )
        except session_signals.IntradayFeedError as exc:
            status["errors"].append(f"Robinhood five-minute SPY feed • {exc}")
            signals["provider_failure"] = True
        except Unavailable:
            status["errors"].append("Intraday bar sequence or timing rejected")
            signals["missing_data"] = True
        except Exception as exc:
            status["errors"].append("intraday " + type(exc).__name__)
            signals["validation_failure"] = True
    slots = session_coverage(t, clock["schedule"], DATA)
    if slots:
        status["session_coverage"] = slots
        if slots["missed"]:
            signals["missing_forecast"] = True
    version = json.loads((shadow.REGISTRY / "selected.json").read_text())[
        "experiment_id"
    ]
    path = DATA / "shadow" / version / (str(target.date()) + ".json")
    if t < opened and ("freeze" in tasks or force) and not path.exists():
        try:
            status["issued"] = shadow.daily(
                report, root=DATA, registry=shadow.REGISTRY
            )["forecast_id"]
        except (Unavailable, ValueError, KeyError, RuntimeError, OSError) as exc:
            status["errors"].append("daily " + type(exc).__name__)
            publish(
                DATA
                / "abstentions"
                / version
                / f"{target.date()}-{report['snapshot']}.json",
                dict(
                    target_date=str(target.date()),
                    abstained=True,
                    cutoff=t.isoformat(),
                    reason="Incomplete or ineligible observations",
                    snapshot=report["snapshot"],
                ),
            )
            signals["missing_forecast"] = True
    status["shadow_frozen"] = path.exists()
    status["shadow_version"] = version
    status["freeze_start"] = (opened - pd.Timedelta("15min")).isoformat()
    status["first_bar_end"] = (opened + pd.Timedelta("5min")).isoformat()
    if "intraday" in tasks and not path.exists():
        signals["missing_forecast"] = True
    close = clock["schedule"].loc[day, "market_close"]
    complete = any(
        r["kind"] == "equity"
        and r["symbol"] == "SPY"
        and r["precision"] == "session"
        and r["provider"] == "nexustrade"
        and stamp(r["observed"]) == close
        for r in report["rows"]
    )
    if (
        not complete
        and t >= close + pd.Timedelta("35min")
        and t - stamp(report["retrieved"]) > pd.Timedelta("35min")
    ):
        signals["collector_failure"] = True
    if not complete and "daily ValueError" in status["errors"]:
        status["errors"].remove("daily ValueError")
        status["errors"].append("Missing completed NexusTrade SPY session " + day)
    status["daily_bar_present"] = complete
    if not complete:
        signals["missing_data"] = True
    evaluated = CONTROL / (version + "-" + report["snapshot"] + ".json")
    if force or (t >= close + pd.Timedelta("15min") and not evaluated.exists()):
        summary = summarize(report)
        publish(evaluated, summary)
    else:
        summary = json.loads(evaluated.read_text()) if evaluated.exists() else {}
    if (
        summary
        and report["expected"] == day
        and (force or t >= close + pd.Timedelta("30min"))
    ):
        dest = DATA / "reports" / (day + ".json")
        if (
            force
            or not dest.exists()
            or json.loads(dest.read_text())["snapshot"] != report["snapshot"]
        ):
            atomic_json(dest, dict(summary, daily_bar_present=complete))
        for period in set(tasks) & {"weekly", "monthly"}:
            publish(
                DATA / period / (day + ".json"),
                dict(
                    summary,
                    experiments=len(
                        list((ROOT / "runs" / "candidates").glob("*/experiment.json"))
                    ),
                ),
            )
    signals["model_drift"] = any(
        v["drift_warning"] for v in summary.get("score_diagnostics", {}).values()
    )
    signals["drawdown"] = any(
        v.get("halted") for v in summary.get("paper", {}).values()
    )
    if signals.get("collector_failure"):
        status["errors"].append(
            "Collector snapshot overdue while daily session missing"
        )
    status["alerts"] = len(update(DATA, report, signals))
    status["max_rss"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    atomic_json(CONTROL / "status.json", status)
    return status


def running():
    CONTROL.mkdir(parents=True, exist_ok=True)
    with (CONTROL / "worker.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        return False


def next_attempt(start, finished, retry):
    """Retry transient failures within the slot. Never sleep through a rollover."""
    slot = start.floor("5min")
    deadline = slot + pd.Timedelta("5min 10s")
    if retry and finished.floor("5min") == slot:
        return min(deadline, finished + pd.Timedelta("45s"))
    return deadline


def watch(source, paper, once=False):
    CONTROL.mkdir(parents=True, exist_ok=True)
    log = logging.getLogger("operations")
    log.setLevel(logging.INFO)
    log.addHandler(
        RotatingFileHandler(CONTROL / "events.log", maxBytes=1000000, backupCount=4)
    )
    with (CONTROL / "worker.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            update(DATA, signals={"duplicate_execution": True})
            raise SystemExit("A shadow worker already owns this checkout")
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: STOP.set())
        from .mac_runtime import managed_mac

        mac = managed_mac(CONTROL) if not once else None
        request = CONTROL / "stop"
        request.unlink(missing_ok=True)
        while not STOP.is_set() and not request.exists():
            started = now()
            retry = False
            try:
                if mac:
                    mac.prepare()
                from .tv_telemetry import cycle

                with cycle(DATA) as record:
                    status = tick(source, paper, once)
                    retry = "intraday" in status["tasks"] and (
                        not status.get("intraday")
                        or (status.get("forward_research") or "").startswith(
                            ("Missing", "Unavailable", "Insufficient")
                        )
                    )
                    record.update(
                        tasks=status.get("tasks", []),
                        errors=status.get("errors", []),
                        forecast=status.get("intraday") or status.get("issued"),
                    )
                log.info(json.dumps(status))
                if once:
                    print(json.dumps(status, indent=2))
                    break
            except Exception as exc:
                if once:
                    raise
                retry = isinstance(exc, Unavailable)
                error = dict(at=now().isoformat(), errors=[type(exc).__name__])
                log.error(json.dumps(error))
                atomic_json(CONTROL / "status.json", error)
                update(DATA, {}, dict(collector_failure=True))
            t = now()
            deadline = next_attempt(started, t, retry)
            while not STOP.is_set() and not request.exists() and now() < deadline:
                if mac and (deadline - now()).total_seconds() > 30:
                    try:
                        mac.audit()
                    except OSError as exc:
                        log.warning("Health record unavailable %s", type(exc).__name__)
                STOP.wait(2)
        if mac:
            mac.release()


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=[
            "train",
            "select",
            "once",
            "watch",
            "paper",
            "status",
            "stop",
            "report",
            "backup",
            "halt",
        ],
    )
    parser.add_argument("input", nargs="?")
    parser.add_argument(
        "--source",
        type=Path,
        default=Path(os.environ.get("OPTIONSSIGNAL_SOURCE", DATA)),
    )
    args = parser.parse_args()
    if (
        args.command not in ("train", "select")
        and (ROOT / ".agent_state/managed.json").exists()
    ):
        parser.error(
            "This checkout controls a separate runtime. Use make status or the managed Make targets."
        )
    if args.command in ("train", "select") and not args.input:
        parser.error("Specify a price CSV or experiment ID")
    if args.command == "train":
        print(shadow.freeze(args.input))
    elif args.command == "select":
        shadow.select(args.input)
    elif args.command == "status":
        path = CONTROL / "status.json"
        print(
            json.dumps(
                dict(
                    running=running(),
                    last_tick=json.loads(path.read_text()) if path.exists() else None,
                ),
                indent=2,
            )
        )
    elif args.command == "stop":
        if running():
            (CONTROL / "stop").touch()
    elif args.command == "halt":
        DATA.mkdir(parents=True, exist_ok=True)
        (DATA / "HALT").touch()
    elif args.command == "backup":
        print(backup())
    elif args.command == "report":
        print(json.dumps(summarize(snapshot(args.source)), indent=2))
    else:
        watch(args.source, args.command == "paper", args.command == "once")


if __name__ == "__main__":
    main()
