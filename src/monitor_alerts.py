"""Local, deduplicated alert inbox. No delivery channel or account access."""

import fcntl
import json
import math
import sqlite3

from .live import atomic_json
from .providers.base_provider import now, stamp
from .research_forecast import DATA

MESSAGES = {
    "provider_failure": "One or more provider requests failed.",
    "book_failure": "Robinhood price book needs validation.",
    "missing_data": "Missing market data or incomplete snapshot.",
    "stale_data": "Market data is outside the configured freshness window.",
    "model_drift": "Model drift threshold exceeded.",
    "unusual_model": "Unexpected forecast probability or model behavior.",
    "validation_failure": "Validation failed. Review the evidence before use.",
    "drawdown": "Simulated drawdown limit reached.",
    "loss": "Simulated loss limit reached.",
    "collector_failure": "Collector failed.",
    "duplicate_execution": "Duplicate execution attempt detected.",
    "missing_forecast": "No eligible forecast available in the expected window.",
}
CRITICAL = {
    "provider_failure",
    "validation_failure",
    "drawdown",
    "loss",
    "collector_failure",
}
DEFAULTS = {
    "disabled": [],
    "stale_minutes": 1440,
    "drawdown": 0.05,
    "loss": 250.0,
    "extreme_probability": 0.999,
}


def settings(root, config):
    path = root / "alert_config.json"
    overrides = json.loads(path.read_text()) if path.exists() else {}
    result = {**DEFAULTS, **overrides, **(config or {})}
    if set(result) != set(DEFAULTS):
        raise ValueError("Unknown alert option")
    if not isinstance(result["disabled"], list) or set(result["disabled"]) - (
        set(MESSAGES) | {"forecast", "evaluation", "simulated_trade", "summary"}
    ):
        raise ValueError("Invalid disabled alert list")
    for k in DEFAULTS.keys() - {"disabled"}:
        if not math.isfinite(result[k]) or result[k] <= 0:
            raise ValueError("Alert thresholds must be positive and finite")
    if not 0.5 < result["extreme_probability"] <= 1 or result["drawdown"] > 1:
        raise ValueError("Invalid probability or drawdown threshold")
    return result


def conditions(report, t, cfg):
    simulation = report.get("simulation", {})
    active = set()
    requests = report.get("requests", [])
    issues = report.get("quality", {}).get("issues", [])
    if any(x.get("error") for x in requests) or any(
        x.get("errors") for x in report.get("providers", {}).values()
    ):
        active.add("provider_failure")
    if any(
        x.get("provider") == "robinhood" and x.get("kind") == "book"
        for x in issues + [item for item in requests if item.get("error")]
    ):
        active.add("book_failure")
    if not report.get("rows") or any("missing" in x["issue"] for x in issues):
        active.add("missing_data")
    if report.get("retrieved"):
        age = (t - stamp(report["retrieved"])).total_seconds()
        if age < 0:
            active.add("validation_failure")
        elif age > cfg["stale_minutes"] * 60:
            active.add("stale_data")
    if any("stale" in x["issue"] for x in issues):
        active.add("stale_data")
    if (
        simulation.get("curve")
        and simulation["curve"][-1]["drawdown"] <= -cfg["drawdown"]
    ):
        active.add("drawdown")
    if simulation.get("pnl", 0) <= -cfg["loss"]:
        active.add("loss")
    return active


def update(root=DATA, report=None, signals=None, config=None):
    """Poll with the full current signals mapping, e.g. {'model_drift': True}.

    Optional root/alert_config.json overrides DEFAULTS. Events deduplicate forever.
    Conditions notify on onset and can notify again after a clean poll.
    """
    signals = signals or {}
    if set(signals) - MESSAGES.keys():
        raise ValueError("Unknown alert signal")
    cfg = settings(root, config)
    inbox = root / "alerts"
    inbox.mkdir(parents=True, exist_ok=True)
    with (inbox / "poll.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        t = now()
        path = inbox / "inbox.json"
        old = json.loads(path.read_text()) if path.exists() else {}
        events = {}
        if report is None:
            snapshot = root / "latest.json"
            report = json.loads(snapshot.read_text()) if snapshot.exists() else {}
        active = conditions(report, t, cfg)
        active.update(k for k, v in signals.items() if v)
        for folder, pattern, event in (
            ("forecasts", "*.json", "forecast"),
            ("shadow", "*/*.json", "forecast"),
            ("outcomes", "*.json", "evaluation"),
            ("shadow_outcomes", "*/*.json", "evaluation"),
            ("reports", "*.json", "summary"),
            ("intraday", "*/*.json", "forecast"),
            ("intraday_outcomes", "*/*.json", "evaluation"),
        ):
            for record in sorted((root / folder).glob(pattern)):
                key = str(record.relative_to(root))
                if key in old.get("seen", {}):
                    continue
                data = json.loads(record.read_text())
                if event == "forecast":
                    if data.get("abstained"):
                        continue
                    p = data.get("probability_up")
                    if not isinstance(p, (int, float)) or not 0 <= p <= 1:
                        active.add("validation_failure")
                        continue
                    message = f"{folder} • {data.get('target_date', record.stem)} • SPY up {p:.2%}"
                else:
                    message = f"{folder} • {record.stem} • {event} recorded"
                events[key] = (event, message)
        ledger = root / "paper.sqlite"
        if ledger.is_file():
            from .paper import PaperBook

            try:
                book = PaperBook(ledger, readonly=True)
                for item in book.journal():
                    if item["status"] == "filled":
                        key = f"paper/{item['strategy']}/{item['at']}/{item['side']}"
                        events[key] = (
                            "simulated_trade",
                            f"Simulated {item['strategy']} • {item['side']} at {item['at']}",
                        )
                for s in book.summary().values():
                    if s["drawdown"] <= -cfg["drawdown"]:
                        active.add("drawdown")
                    if s["realized"] + s["unrealized"] <= -cfg["loss"]:
                        active.add("loss")
            except (sqlite3.Error, ValueError, TypeError, ArithmeticError, KeyError):
                active.add("validation_failure")
        for order in report.get("simulation", {}).get("orders", []):
            if order.get("mode") == "SIMULATED" and order.get("symbol") == "SPY":
                key = f"trade/{order['time']}/{order['side']}"
                events[key] = (
                    "simulated_trade",
                    f"Simulated SPY {order['side']} at {order['time']}",
                )
        for f in report.get("attempts", []):
            if "probability_up" in f:
                p = f["probability_up"]
                if not isinstance(p, (int, float)) or not 0 <= p <= 1:
                    active.add("validation_failure")
                elif max(p, 1 - p) >= cfg["extreme_probability"]:
                    active.add("unusual_model")
        disabled = set(cfg["disabled"])
        active -= disabled
        previous = set(old.get("active", []))
        seen = old.get("seen", {})
        pending = [(k, MESSAGES[k]) for k in sorted(active - previous)]
        pending += [
            v for k, v in events.items() if k not in seen and v[0] not in disabled
        ]
        seen.update(dict.fromkeys(events, True))
        new = [
            dict(
                category=k,
                message=message,
                time=t.isoformat(),
                severity="critical"
                if k in CRITICAL
                else "warning"
                if k in MESSAGES
                else "info",
            )
            for k, message in pending
        ]
        atomic_json(
            path,
            dict(
                checked_at=t.isoformat(),
                active=sorted(active),
                seen=seen,
                history=(old.get("history", []) + new)[-500:],
            ),
        )
        return new
