"""Read-only chart feed. Candle indices are exchange bar ends in UTC."""

import json
from functools import lru_cache

import numpy as np
import pandas as pd
import pandas_market_calendars as mcal

from .providers.base_provider import stamp, now

ET = "America/New_York"
OHLCV = ["open", "high", "low", "close", "volume"]
WIDTHS = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "4h": 240}
AGG = dict(
    open="first", high="max", low="min", close="last", volume="sum", available="max"
)


@lru_cache(maxsize=48)
def calendar(begin, end):
    return mcal.get_calendar("NYSE").schedule(begin, end)


def empty():
    return pd.DataFrame(
        columns=[*OHLCV, "available"], index=pd.DatetimeIndex([], tz="UTC", name="end")
    )


def normalize(rows, minutes=5, as_of=None, symbol="SPY", provider="robinhood"):
    """Reject malformed observations, prefer the earliest valid received version."""
    cutoff = stamp(as_of) if as_of is not None else now()
    precision = {1: "minute start", 5: "5minute start", 0: "session"}[minutes]
    values = []
    for r in rows:
        if (
            r.get("kind"),
            r.get("provider"),
            r.get("symbol"),
            r.get("precision"),
            r.get("session"),
            r.get("basis"),
            r.get("validation"),
        ) != (
            "equity",
            provider,
            symbol,
            precision,
            "regular",
            "split adjusted",
            "valid",
        ):
            continue
        end = stamp(r["observed"]) + pd.Timedelta(minutes=minutes)
        available = stamp(r["available"])
        if not end <= available <= stamp(r["retrieved"]) <= cutoff:
            continue
        values.append([end, available, *[float(r["values"][k]) for k in OHLCV]])
    if not values:
        return empty()
    f = pd.DataFrame(values, columns=["end", "available", *OHLCV])
    if not (
        np.isfinite(f[OHLCV]).all().all()
        and (f.volume >= 0).all()
        and (f.low > 0).all()
        and (f.low <= f[["open", "close"]].min(axis=1)).all()
        and (f.high >= f[["open", "close"]].max(axis=1)).all()
    ):
        raise ValueError("Invalid OHLCV observation")
    if f.drop_duplicates().duplicated(["end", "available"]).any():
        raise ValueError("Ambiguous candle revision at identical receipt time")
    f = f.sort_values(["end", "available"]).drop_duplicates("end").set_index("end")
    sched = calendar(str(f.index.min().date()), str(f.index.max().date()))
    days = sched.reindex(f.index.tz_convert(ET).tz_localize(None).normalize())
    ends = pd.Series(f.index, index=days.index)
    valid = (
        ends.eq(days.market_close)
        if not minutes
        else (
            ends.gt(days.market_open)
            & ends.le(days.market_close)
            & ((ends - days.market_open) % pd.Timedelta(minutes=minutes)).eq(
                pd.Timedelta(0)
            )
        )
    )
    if not valid.all():
        raise ValueError("Candle outside exchange calendar grid")
    return f[[*OHLCV, "available"]]


def aggregate(frame, timeframe="5m", base=5):
    """Discard any bucket lacking an exchange constituent. Never bridge gaps."""
    if frame.empty:
        return empty()
    if (
        not frame.index.is_unique
        or frame.index.tz is None
        or not frame.index.is_monotonic_increasing
    ):
        raise ValueError("Require increasing timezone-aware unique candle ends")
    if timeframe not in (*WIDTHS, "1D", "1W") or (
        timeframe in WIDTHS and (not base or WIDTHS[timeframe] % base)
    ):
        raise ValueError("Unsupported source resolution")
    f = frame.tz_convert("UTC").copy()
    if "available" not in f:
        f["available"] = f.index
    if timeframe == "1D" and base == 0 or WIDTHS.get(timeframe) == base:
        return f
    weeks = f.index.tz_convert(ET).tz_localize(None).to_period("W-FRI")
    sched = calendar(str(weeks[0].start_time.date()), str(weeks[-1].end_time.date()))
    closes = sched.market_close.groupby(sched.index.to_period("W-FRI")).transform("max")
    keys = []
    for day, row in sched.iterrows():
        if not base:
            keys.append((row.market_close, closes[day]))
            continue
        ticks = pd.date_range(
            row.market_open, row.market_close, freq=f"{base}min", inclusive="right"
        )
        if timeframe in WIDTHS:
            bins = (ticks - row.market_open).ceil(
                f"{WIDTHS[timeframe]}min"
            ) + row.market_open
            keys.extend(
                zip(ticks, bins.where(bins <= row.market_close, row.market_close))
            )
        else:
            stop = closes[day] if timeframe == "1W" else row.market_close
            keys.extend((t, stop) for t in ticks)
    expected = pd.Series(dict(keys), name="end")
    actual = expected.reindex(f.index)
    if actual.isna().any():
        raise ValueError("Unexpected exchange timestamp")
    counts = actual.value_counts()
    complete = counts.eq(expected.value_counts().reindex(counts.index))
    return f.groupby(actual).agg(AGG).loc[lambda q: complete.reindex(q.index)]


@lru_cache(maxsize=256)
def _read(filename, mtime, size, minutes, symbol, provider):
    data = json.loads(filename.read_text())
    precision = {1: "minute start", 5: "5minute start", 0: "session"}[minutes]
    return [
        r
        for r in data.get("rows", [])
        if r.get("symbol") == symbol
        and r.get("provider") == provider
        and r.get("precision") == precision
        and r.get("kind") == "equity"
    ]


def files(root, minutes):
    if not minutes:
        return [root / "latest.json"] if (root / "latest.json").is_file() else []
    paths = sorted((root / "chart_archive").glob(f"{minutes}m-*.json"))
    if minutes == 5:
        paths.extend(sorted((root / "snapshots").glob("*.json")))
        paths.extend(sorted((root / "bar_receipts").glob("*/*.json")))
        if (root / "latest.json").is_file():
            paths.append(root / "latest.json")
    return paths


@lru_cache(maxsize=10)
def _load(manifest, minutes, symbol, provider):
    rows = []
    for path, mtime, size in manifest:
        rows.extend(_read(path, mtime, size, minutes, symbol, provider))
    return normalize(rows, minutes, symbol=symbol, provider=provider)


def bars(root, minutes=5, symbol="SPY", as_of=None, provider=None):
    provider = provider or ("robinhood" if minutes else "nexustrade")
    paths = files(root, minutes)
    manifest = tuple((p, s.st_mtime_ns, s.st_size) for p in paths for s in [p.stat()])
    if as_of is not None:
        return normalize(
            (
                row
                for args in manifest
                for row in _read(*args, minutes, symbol, provider)
            ),
            minutes,
            as_of,
            symbol,
            provider,
        )
    return _load(manifest, minutes, symbol, provider).copy()


def chart_frame(root, timeframe="5m", symbol="SPY", as_of=None):
    base = 0 if timeframe in ("1D", "1W") else 1 if timeframe == "1m" else 5
    return aggregate(bars(root, base, symbol, as_of), timeframe, base)


def epoch(t):
    return int(stamp(t).timestamp())


def candles(f):
    return [
        dict(time=epoch(t), **{k: float(v) for k, v in zip(OHLCV, values)})
        for t, *values in f[OHLCV].itertuples(name=None)
    ]


def points(series):
    return [
        dict(
            time=epoch(t),
            **({"value": float(v)} if pd.notna(v) and np.isfinite(v) else {}),
        )
        for t, v in series.items()
    ]
