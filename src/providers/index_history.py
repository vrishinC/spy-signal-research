"""Build a historical VIX close series. Do not impute skipped or interpolated dates."""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pandas_market_calendars as mcal

from ..research_forecast import publish
from .base_provider import Gateway, stamp
from .robinhood_provider import RobinhoodProvider

ROOT = Path("data/research_indexes")


def extract(receipt):
    (item,) = receipt["results"]
    args = receipt["args"]
    if (
        receipt["provider"] != "robinhood"
        or item["symbol"] != "VIX"
        or args["instrument_ids"] != [item["instrument_id"]]
        or item["interval"] != "day"
        or item.get("next_end_time")
    ):
        raise ValueError("wrong or incomplete index")
    calendar = mcal.get_calendar("NYSE").schedule(args["start_time"], args["end_time"])
    received = stamp(receipt["retrieved"])
    values = {}
    for bar in item["bars"]:
        if bar.get("interpolated"):
            continue
        t = stamp(bar["begins_at"]).tz_localize(None)
        value = float(bar["close_value"])
        if (
            t in values
            or t not in calendar.index
            or calendar.loc[t, "market_close"] > received
            or not np.isfinite(value)
            or value <= 0
        ):
            raise ValueError("invalid daily index close")
        values[t] = value
    if not values:
        raise ValueError("no observed sessions")
    return pd.Series(values, name="close").sort_index().rename_axis("date")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", nargs=2, metavar=("START", "END"))
    args = parser.parse_args()
    if args.fetch:
        gateway = Gateway()
        try:
            provider = RobinhoodProvider(gateway)
            lookup, _ = provider.data("index_quotes", "quotes", symbols=["VIX"])
            (item,) = lookup
            query = dict(
                start_time=args.fetch[0],
                end_time=args.fetch[1],
                interval="day",
                instrument_ids=[item["instrument_id"]],
            )
            results, t = provider.data("index_historicals", **query)
            receipt = dict(
                provider=provider.name,
                retrieved=t.isoformat(),
                args=query,
                results=results,
            )
            extract(receipt)
            publish(ROOT / (t.strftime("%Y%m%dT%H%M%S%fZ") + ".json"), receipt)
        finally:
            gateway.client.close()
    path = max(ROOT.glob("*.json"), default=None)
    if path is None:
        parser.error(
            "No cached VIX history. Supply --fetch START END to retrieve a receipt."
        )
    series = extract(json.loads(path.read_text()))
    series.to_csv(path.with_suffix(".csv"))
    print(path.with_suffix(".csv"), len(series))
