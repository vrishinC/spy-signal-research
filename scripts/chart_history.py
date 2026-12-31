"""Optional, explicit SPY chart import. Never supplies training or recorded inference."""

import argparse
from pathlib import Path
import pandas as pd
from src.providers.base_provider import Gateway, observation, stamp, Unavailable
from src.providers.robinhood_provider import RobinhoodProvider
from src.research_forecast import publish
from src.tv_data import normalize, calendar


def fetch(provider, minutes, start, end):
    interval = {1: "minute", 5: "5minute"}[minutes]
    results, received = provider.data(
        "equity_historicals",
        symbols=["SPY"],
        interval=interval,
        start_time=start,
        end_time=end,
        bounds="regular",
        adjustment_type="split",
    )
    (series,) = results
    if (series["symbol"], series["interval"], series["bounds"]) != (
        "SPY",
        interval,
        "regular",
    ) or series.get("next_end_time"):
        raise Unavailable("Unexpected or partial equity history")
    rows = []
    for b in series["bars"]:
        t = stamp(b["begins_at"])
        if (
            b.get("interpolated")
            or b["session"] != "reg"
            or t + pd.Timedelta(minutes=minutes) > received
        ):
            continue
        v = {
            field: float(b[field + "_price"])
            for field in ("open", "high", "low", "close")
        }
        rows.append(
            observation(
                "robinhood",
                "equity",
                "SPY",
                t,
                received,
                "split adjusted",
                "regular",
                dict(v, volume=float(b["volume"])),
                precision=interval + " start",
            )
        )
    f = normalize(rows, minutes)
    expected = [
        t
        for s in calendar(start, end).itertuples()
        for t in pd.date_range(
            s.market_open, s.market_close, freq=f"{minutes}min", inclusive="right"
        )
    ]
    if (
        not rows
        or len(f) != len(rows)
        or not f.index.equals(pd.DatetimeIndex(expected))
    ):
        raise Unavailable("History missing regular-session bars")
    return dict(
        rows=rows,
        retrieved=received.isoformat(),
        source="Robinhood historical chart import",
        purpose="reconstructed only",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("minutes", type=int, choices=(1, 5))
    parser.add_argument("start", type=lambda v: str(pd.Timestamp(v).date()))
    parser.add_argument("end", type=lambda v: str(pd.Timestamp(v).date()))
    args = parser.parse_args()
    path = args.root / "chart_archive" / f"{args.minutes}m-{args.start}-{args.end}.json"
    if path.exists():
        parser.error("Already imported")
    gateway = Gateway()
    try:
        receipt = fetch(RobinhoodProvider(gateway), args.minutes, args.start, args.end)
        saved = publish(path, receipt)
        print(path.name, len(saved["rows"]), saved["retrieved"])
    finally:
        gateway.client.close()
