"""Independent shadow publication, without replay or broker interfaces."""

import hashlib
import json
import logging
from pathlib import Path
import pandas as pd
from .providers.base_provider import stamp, now
from .research_forecast import publish
from .tv_data import bars, calendar, ET
from .forward_signals import HORIZONS, equity


def artifacts(root):
    return Path(root).parents[1] / "runs" / "forward"


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def expected(bar, horizon):
    bar = stamp(bar)
    day = bar.tz_convert(ET).date()
    schedule = calendar(str(day), str(day + pd.Timedelta(days=12)))
    session = schedule.iloc[0]
    step = pd.Timedelta(minutes=5)
    if (
        not session.market_open < bar < session.market_close
        or (bar - session.market_open) % step
    ):
        return None
    if horizon == "next":
        if bar != session.market_close - step:
            return None
        return schedule.iloc[1].market_close
    end = (
        session.market_close if horizon == "remaining" else bar + pd.Timedelta(horizon)
    )
    return end if end <= session.market_close else None


def capture(root, benchmark):
    """Called only in the existing locked worker after the original publish."""
    from .forward_features import build, evidence
    from .forward_models import predict

    folder = artifacts(root)
    seal = json.loads((folder / "seal.json").read_text())
    if seal["sha256"] != fingerprint(folder / "models.json"):
        raise ValueError("Changed model")
    for filename, digest in seal["sources"].items():
        if fingerprint(Path(__file__).with_name(filename)) != digest:
            raise ValueError("Changed feature code")
    t = now()
    bar = stamp(benchmark["bar_end"])
    if (
        stamp(seal["sealed_at"]) >= bar
        or t.floor("5min") != bar
        or stamp(benchmark["issued_at_utc"]) > t
    ):
        return "Outside issuance window"
    dest = root / "forward_issues" / str(bar.date()) / (bar.strftime("%H%M") + ".json")
    if dest.exists():
        return "Already recorded"
    f = bars(root, 5, as_of=t)
    if (
        f.empty
        or f.index[-1] != bar
        or abs(f.close.iloc[-1] - benchmark["price"]) > 1e-6
    ):
        return "Missing or conflicting bar"
    features = build(f, as_of=t)
    results = predict(f, features, folder)
    issued = now()
    if issued.floor("5min") != bar:
        return "Expired during calculation"
    rows = []
    for item in results:
        h = item["horizon"]
        end = stamp(item["target_end_utc"])
        if (
            h not in HORIZONS
            or expected(bar, h) != end
            or issued >= end
            or stamp(item["bar_end"]) != bar
            or stamp(item["frozen_at_utc"]) >= bar
        ):
            raise ValueError("Stale or invalid target")
        r = dict(
            item,
            scope="Forward",
            issued_at_utc=issued.isoformat(),
            target_date=str(bar.date()),
            target_close_utc=end.isoformat(),
            cutoff=t.isoformat(),
            model="Forward logistic · shadow",
            forecast_id=f"forward-{h}-{bar.isoformat()}",
            provider="robinhood",
            data_quality="As received at cutoff",
            regime_evidence=evidence(features),
            eligible=False,
            abstained=False,
            input_available=f.available.max().isoformat(),
            seal=seal["sha256"],
        )
        from .forward_options import evaluate

        r["decision"] = equity(r)
        r["options"] = evaluate(root, r)
        rows.append(r)
    if len(set(r["horizon"] for r in rows)) != len(rows):
        raise ValueError("Repeated horizon")
    if not rows:
        return "Insufficient eligible inputs"
    finished = now()
    if finished.floor("5min") != bar:
        return "Expired before publication"
    for r in rows:
        r["model_completed_utc"] = r["issued_at_utc"]
        r["issued_at_utc"] = finished.isoformat()
    publish(dest, dict(rows=rows))
    return f"{len(rows)} shadow records"


def observe(root, benchmark):
    try:
        if not (artifacts(root) / "seal.json").exists():
            return "No research bundle"
        return capture(root, benchmark)
    except Exception as exc:
        logging.getLogger(__name__).warning(
            "Forward research unavailable %s", type(exc).__name__
        )
        return "Unavailable · " + type(exc).__name__


def records(root, as_of=None):
    """Read immutable issues. Join realized returns only from received mature bars."""
    until = now() if as_of is None else stamp(as_of)
    paths = sorted((root / "forward_issues").glob("*/*.json"))
    if not paths:
        return []
    f = bars(root, 5, as_of=until)
    rows = []
    seen = set()
    for path in paths:
        for r in json.loads(path.read_text())["rows"]:
            issued = stamp(r["issued_at_utc"])
            if issued > until:
                continue
            bar = stamp(r["bar_end"])
            end = stamp(r["target_end_utc"])
            if not (
                stamp(r["frozen_at_utc"])
                < bar
                <= stamp(r["input_available"])
                <= stamp(r["cutoff"])
                <= issued
                < end
                and issued.floor("5min") == bar
                and expected(bar, r["horizon"]) == end
            ):
                raise ValueError("Invalid forward timing")
            if r["forecast_id"] in seen:
                raise ValueError("Duplicate forward record")
            seen.add(r["forecast_id"])
            r["outcome"] = None
            if end in f.index and end <= until:
                base = r["price"]
                available = f.at[end, "available"]
                if r["horizon"] == "next":
                    start = calendar(str(end.date()), str(end.date())).iloc[
                        0
                    ].market_open + pd.Timedelta("5min")
                    if start not in f.index:
                        rows.append(r)
                        continue
                    base = f.at[start, "open"]
                    available = max(available, f.at[start, "available"])
                r.update(
                    outcome=int(f.at[end, "close"] > base),
                    realized_return=f.at[end, "close"] / base - 1,
                    outcome_available=available.isoformat(),
                )
            rows.append(r)
    return rows
