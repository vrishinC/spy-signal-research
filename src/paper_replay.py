"""Historical SPY candle proxy. Quotes, depth and intrabar execution are unavailable."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .paper import PaperBook, session, stamp


def replay(source, directory):
    frame = pd.read_csv(source)
    times = pd.DatetimeIndex([stamp(t) for t in frame.time])
    opened, closed = session(times[0].date())
    if not times.equals(pd.date_range(opened, closed, freq="5min", inclusive="left")):
        raise ValueError("Need one complete regular SPY session")
    p = frame[["open", "high", "low", "close"]]
    if (
        not np.isfinite(p).all().all()
        or (p <= 0).any().any()
        or (p.low > p[["open", "close", "high"]].min(axis=1)).any()
        or (p.high < p[["open", "close", "low"]].max(axis=1)).any()
    ):
        raise ValueError("Invalid OHLC")
    prior_path = Path(__file__).resolve().parents[1] / "models/spy_daily_prior.json"
    prior = json.loads(prior_path.read_text())
    if stamp(
        prior["specification"]["frozen_at_utc"]
    ) >= opened or closed > pd.Timestamp.now(tz="UTC"):
        raise ValueError("Session must be completed and after prior freeze")
    directory.mkdir(exist_ok=False, parents=True)
    book = PaperBook(directory / "paper.sqlite")
    for i, (t, price) in enumerate(zip(times, p.close)):
        targets = {"prior": prior["probability_model"]["constant"] > 0.5}
        if i >= 3:
            targets["technical"] = bool(price > p.close.iloc[i - 3 : i].mean())
        book.step(
            t + pd.Timedelta(minutes=5),
            price - 0.005,
            price + 0.005,
            targets,
            source="candle_proxy",
        )
    book.reconcile()
    result = dict(
        mode="Historical SPY five-minute candle proxy, assumed one-cent spread",
        session=str(opened.date()),
        source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
        prior_sha256=hashlib.sha256(prior_path.read_bytes()).hexdigest(),
        portfolios=book.summary(),
    )
    (directory / "summary.json").write_text(
        json.dumps(result, allow_nan=False, indent=2)
    )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    result = replay(args.source, args.directory)
    print(
        json.dumps(
            {
                k: {
                    field: s[field]
                    for field in (
                        "equity",
                        "costs",
                        "trades",
                        "position",
                        "max_drawdown",
                        "signals",
                    )
                }
                for k, s in result["portfolios"].items()
            },
            indent=2,
        )
    )
