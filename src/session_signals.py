"""Confirmed five-minute forecasts. The final-direction and remaining targets are distinct."""

import json


import numpy as np
import pandas as pd

from .experiments import digest
from .intraday import probability_up
from .tv_telemetry import stage
from .nexus_live import LiveDataError
from .providers.base_provider import Gateway, Unavailable, fresh, now, stamp
from .providers.provider_manager import ProviderManager
from .providers.robinhood_provider import RobinhoodProvider
from .research_forecast import DATA, ROOT, publish

MODEL = ROOT / "models" / "spy_intraday_model.json"
BAR = pd.Timedelta(minutes=5)


# Only these fixed diagnostic labels may enter the scheduler log.
_PROVIDER_ERRORS = {
    "OAuth required": "authorization required",
    "permission denied": "permission denied",
    "tool unavailable": "method unavailable",
    "MCP connection or authorization failed": "connection or authorization failed",
    "rate limit or timeout": "rate limit or timeout",
    "provider error": "provider error",
    "schema or data validation failed": "invalid response",
    "input schema mismatch": "input schema mismatch",
    "response schema changed": "response schema changed",
    "no observations": "no observations",
    "duplicate observation": "duplicate bar",
    "partial history": "partial history",
    "restricted, missing or paginated data": "incomplete history",
    "bar outside regular exchange grid": "off-grid bar",
}


class IntradayFeedError(Unavailable):
    def __init__(self, reason):
        super().__init__(_PROVIDER_ERRORS.get(reason, "unclassified feed failure"))


def confirmed(rows, session, cutoff):
    start, end = session.market_open, session.market_close
    slot = cutoff.floor("5min")
    if not start + BAR <= slot < end:
        raise Unavailable("Outside intraday forecast window")
    expected = pd.date_range(start, slot, freq="5min", inclusive="left")
    if len(rows) != len(expected):
        raise Unavailable("Missing completed intraday bars")
    for row, t in zip(rows, expected):
        if (
            row["kind"] != "equity"
            or row["symbol"] != "SPY"
            or row["session"] != "regular"
            or row["precision"] != "5minute start"
            or row["provider"] != "robinhood"
            or row["basis"] != "split adjusted"
            or not fresh(row, cutoff)
            or stamp(row["observed"]) != t
            or t + BAR > stamp(row["available"])
        ):
            raise Unavailable("Invalid bar convention or availability")
        v = row["values"]
        if not (
            0
            < v["low"]
            <= min(v["open"], v["close"])
            <= max(v["open"], v["close"])
            <= v["high"]
            and v["volume"] >= 0
            and all(
                np.isfinite(v[k]) for k in ("low", "high", "open", "close", "volume")
            )
        ):
            raise Unavailable("Invalid intraday price")
    return slot


def score(rows, session, cutoff, issued):
    with stage(2, "Robinhood · completed prefix", len(rows)):
        slot = confirmed(rows, session, cutoff)
    model = json.loads(MODEL.read_text())
    day = str(slot.date())
    with stage(11, "Training cutoff and exchange clock", 1):
        if day <= model["trained_through"] or not cutoff <= issued < min(
            session.market_close, slot + BAR
        ):
            raise Unavailable("Ineligible intraday timestamp")
    with stage(3, "Price and time inputs", len(rows)):
        price = rows[-1]["values"]["close"]
        anchor = rows[0]["values"]["close"]
        left = (session.market_close - slot).total_seconds() / 60
    with stage(9, "Frozen intraday logistic", 1):
        p = probability_up(model, price, anchor, left)
    return dict(
        forecast_id=f"final-{slot.isoformat()}",
        target_date=day,
        issued_at_utc=issued.isoformat(),
        cutoff=cutoff.isoformat(),
        bar_end=slot.isoformat(),
        target_open_utc=session.market_open.isoformat(),
        target_close_utc=session.market_close.isoformat(),
        horizon="Current session close versus regular open",
        model="Frozen intraday logistic",
        model_version=digest(MODEL),
        feature_version="price_signal_v1",
        probability_up=p,
        probability_down_or_flat=1 - p,
        baseline_probability=None,
        price=price,
        opening_sample=anchor,
        provider="robinhood",
        validation="Experimental cross-provider application",
        abstained=False,
        status="SHADOW",
        data_quality="Complete five-minute prefix",
        minutes_left=left,
    )


def poll(session, paper=False, root=DATA):
    t = now()
    day = str(session.market_open.date())
    path = root / "intraday" / day / (t.floor("5min").strftime("%H%M") + ".json")
    if path.exists():
        return json.loads(path.read_text())
    try:
        gateway = Gateway()
    except (LiveDataError, OSError):
        raise IntradayFeedError("MCP connection or authorization failed") from None
    try:
        manager = ProviderManager(RobinhoodProvider(gateway))
        with stage(1, "Robinhood MCP") as event:
            rows = manager.get(
                "equity", "robinhood", interval="5minute", start=day, end=day
            )
            if not rows:
                reason = manager.audit[-1].get("error") if manager.audit else None
                raise IntradayFeedError(reason)
            event["count"] = len(rows)
    finally:
        gateway.client.close()
    cutoff = now()
    if cutoff.floor("5min") != t.floor("5min"):
        raise Unavailable("Bar rolled during request")
    forecast = score(rows, session, cutoff, now())
    receipt = publish(
        root / "bar_receipts" / day / path.name, dict(rows=rows, forecast=forecast)
    )
    # If interrupted after a ledger commit, retry that exact decision and receipt.
    rows, forecast = receipt["rows"], receipt["forecast"]
    cutoff = stamp(forecast["cutoff"])
    if paper:
        from .paper import PaperBook
        from .shadow import prior_probability

        # A fixed one-cent proxy spread. Do not mix proxy ticks with quoted books.
        mid = forecast["price"]
        with stage(12, "Paper lag and volume gate", 1) as check:
            rejected = (
                cutoff - stamp(forecast["bar_end"])
            ).total_seconds() > 120 or rows[-1]["values"]["volume"] < 1
            check["result"] = "Abstain" if rejected else "Eligible for ledger checks"
        if rejected:
            forecast["paper"] = "Abstained. Delayed or empty bar."
        else:
            account = PaperBook(root / "paper.sqlite")
            signals = {}
            try:
                signals["prior"] = prior_probability() > 0.5
            except (LiveDataError, OSError, KeyError, ValueError, TypeError):
                forecast["paper_warning"] = (
                    "Daily benchmark unavailable. Prior signal omitted."
                )
            if len(rows) >= 4:
                signals["technical"] = bool(
                    mid > np.mean([x["values"]["close"] for x in rows[-4:-1]])
                )
            with stage(13, "PaperBook · conditional decisions", len(signals)):
                account.step(
                    forecast["bar_end"],
                    mid - 0.005,
                    mid + 0.005,
                    signals,
                    available=forecast["issued_at_utc"],
                    source="candle_proxy",
                    halt=(root / "HALT").exists(),
                )
            forecast["paper"] = (
                "Candle proxy. One-cent assumed spread and next eligible tick."
            )
    with stage(14, "Intraday archive", 1):
        return publish(path, forecast)


def settle(report, root=DATA):
    """Keep labels separate. Never backfill missing forecast slots."""
    count = 0
    for row in report["rows"]:
        if (
            row["kind"] != "equity"
            or row["provider"] != "robinhood"
            or row["symbol"] != "SPY"
            or row["session"] != "regular"
            or row["precision"] != "session"
            or row["basis"] != "split adjusted"
            or not fresh(row, now())
        ):
            continue
        day = row["observed"][:10]
        for path in (root / "intraday" / day).glob("*.json"):
            prediction = json.loads(path.read_text())
            if (
                not stamp(prediction["issued_at_utc"])
                < stamp(prediction["target_close_utc"])
                == stamp(row["observed"])
            ):
                continue
            close = row["values"]["close"]
            result = publish(
                root / "intraday_outcomes" / day / path.name,
                dict(
                    forecast_id=prediction["forecast_id"],
                    available=row["available"],
                    final_up=int(close > row["values"]["open"]),
                    remaining_up=int(close > prediction["price"]),
                ),
            )
            count += int(result["forecast_id"] == prediction["forecast_id"])
    return count
