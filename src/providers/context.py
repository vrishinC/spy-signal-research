"""Collect a single market-data batch and replay immutable, revision-aware histories."""

import argparse
from io import StringIO
import hashlib
import json
from pathlib import Path

import pandas as pd
import pandas_market_calendars as mcal

from .base_provider import Gateway, Unavailable, now, stamp
from .robinhood_provider import RobinhoodProvider
from ..research_forecast import publish
from direction_model import read_prices

SYMBOLS = (
    "SPY QQQ IWM DIA TLT HYG GLD XLB XLC XLE XLF XLI XLK XLP XLRE XLU XLV XLY".split()
)
ROOT = Path("data/research_context")


def normalize(receipt):
    """Assign market close times separately from first receipt, never backdate access."""
    received = stamp(receipt["retrieved"])
    args = receipt["args"]
    if (
        receipt["provider"] != "robinhood"
        or args["adjustment_type"] != "split"
        or args["bounds"] != "regular"
        or args["interval"] != "day"
    ):
        raise ValueError("unknown source or price conventions")
    sessions = mcal.get_calendar("NYSE").schedule(args["start_time"], args["end_time"])
    sessions = sessions.loc[sessions.market_close <= received]
    frames = {}
    for item in receipt["results"]:
        symbol = item["symbol"]
        if (
            symbol not in SYMBOLS
            or symbol in frames
            or item.get("next_end_time")
            or item["bounds"] != "regular"
            or item["interval"] != "day"
        ):
            raise ValueError("unexpected or incomplete history")
        bars = item["bars"]
        if not bars or any(
            bar["session"] != "reg" or bar.get("interpolated") for bar in bars
        ):
            raise ValueError("invalid regular session bars")
        dates = pd.DatetimeIndex(
            [stamp(b["begins_at"]).tz_localize(None) for b in bars]
        )
        if not dates.equals(sessions.index[: len(dates)]):
            raise ValueError("missing, duplicate or misaligned sessions")
        frame = pd.DataFrame(
            [
                {
                    **{
                        k: float(b[k + "_price"])
                        for k in ("open", "high", "low", "close")
                    },
                    "volume": float(b["volume"]),
                }
                for b in bars
            ],
            index=dates,
        )
        frame.index.name = "date"
        frames[symbol] = read_prices(StringIO(frame.to_csv()))
    if (
        set(frames) != set(args["symbols"])
        or len({len(f) for f in frames.values()}) != 1
    ):
        raise ValueError("unequal market coverage")
    return frames


def as_of(root, cutoff):
    frames, versions = {}, []
    for path in sorted(root.glob("*.json")):
        raw = path.read_bytes()
        receipt = json.loads(raw)
        received = stamp(receipt["retrieved"])
        if received > stamp(cutoff):
            continue
        if versions and stamp(versions[-1]["available"]) >= received:
            raise ValueError("ambiguous receipt sequence")
        revised = {}
        for symbol, frame in normalize(receipt).items():
            if symbol in frames:
                prior = frames[symbol]
                common = prior.index.intersection(frame.index)
                changed = prior.loc[common].ne(frame.loc[common]).any(axis=1)
                revised[symbol] = common[changed].strftime("%Y-%m-%d").tolist()
                frame = pd.concat([prior.drop(common), frame]).sort_index()
            frames[symbol] = frame
        versions.append(
            dict(
                available=received.isoformat(),
                published=None,
                ingested=received.isoformat(),
                provider=receipt["provider"],
                sha256=hashlib.sha256(raw).hexdigest(),
                revised=revised,
                requested_end=receipt["args"]["end_time"],
            )
        )
    return frames, versions


def update(root, provider, start, end):
    """Refresh the latest session for late revisions, skip fully cached requests."""
    frames, versions = as_of(root, now())
    if versions:
        if set(frames) != set(SYMBOLS):
            raise ValueError("incompatible previous universe")
        last = frames["SPY"].index[-1]
        if pd.Timestamp(end) <= last:
            return
        start = str(last.date())
    args = dict(
        symbols=SYMBOLS,
        start_time=start,
        end_time=end,
        interval="day",
        bounds="regular",
        adjustment_type="split",
    )
    results, t = provider.data("equity_historicals", **args)
    receipt = dict(
        provider=provider.name, retrieved=t.isoformat(), args=args, results=results
    )
    normalize(receipt)
    publish(root / (t.strftime("%Y%m%dT%H%M%S%fZ") + ".json"), receipt)


def export(root, cutoff):
    frames, versions = as_of(root, cutoff)
    if not versions:
        raise Unavailable("No history available by cutoff")
    # Each replay depends on the entire ordered sequence, including overlapping revisions.
    digest = (
        versions[0]["sha256"]
        if len(versions) == 1
        else hashlib.sha256("".join(v["sha256"] for v in versions).encode()).hexdigest()
    )
    out = root / digest[:16]
    out.mkdir(parents=True, exist_ok=True)
    for symbol, frame in frames.items():
        frame.to_csv(out / (symbol + ".csv"))
    publish(
        out / "manifest.json",
        dict(
            versions=versions,
            basis="split adjusted",
            event_time="NYSE session close",
            first=str(frame.index.min().date()),
            last=str(frame.index.max().date()),
            sessions=len(frame),
        ),
    )
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--update-through",
        help="Last completed session, YYYY-MM-DD. Enables read-only network call",
    )
    parser.add_argument("--start", default="2022-01-01")
    parser.add_argument("--as-of", default=None)
    opts = parser.parse_args()
    if opts.update_through:
        gateway = Gateway()
        try:
            update(ROOT, RobinhoodProvider(gateway), opts.start, opts.update_through)
        finally:
            gateway.client.close()
    output = export(ROOT, opts.as_of or now())
    manifest = json.loads((output / "manifest.json").read_text())
    print(output, "through", manifest["last"])
    requested = manifest["versions"][-1]["requested_end"]
    if mcal.get_calendar("NYSE").schedule(manifest["last"], requested).shape[0] > 1:
        print("Warning: trailing sessions missing through", requested)
