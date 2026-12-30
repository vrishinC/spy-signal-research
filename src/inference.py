"""Use the training transforms on immutable, available data only."""

from io import StringIO

import numpy as np
import pandas as pd
import pandas_market_calendars as mcal

from direction_model import PRICE, price_features, read_prices

from .data_loader import validate_sessions
from .feature_engineering import build_frame
from .nexus_live import LiveDataError


def available_chain(chain, prices, cutoff):
    """Take one in-memory copy. Reject backdated and unpublished EOD rows."""
    if chain is None or "unadjusted_close" not in prices:
        raise ValueError("Missing chain or as-traded spot")
    data = pd.read_csv(chain)
    dates = pd.to_datetime(data["date"])
    closes = (
        mcal.get_calendar("NYSE")
        .schedule(prices.index.min(), prices.index.max())
        .market_close
    )
    previous = dates.map(closes)
    if previous.isna().any() or not dates.isin(prices.index).all():
        raise ValueError("Unknown chain session")
    for field in ("observed", "published", "retrieved", "available"):
        times = data[field].map(pd.Timestamp)
        if any(pd.isna(t) or t.tzinfo is None for t in times):
            raise ValueError("Chain timestamps require timezones")
        current = pd.to_datetime(times, utc=True)
        if (
            (field == "observed" and not current.eq(previous).all())
            or (current < previous).any()
            or (current > cutoff).any()
        ):
            raise ValueError("Chain was unavailable at cutoff")
        previous = current
    if (
        not data["provider"].str.strip().fillna("").ne("").all()
        or data.provider.nunique() != 1
    ):
        raise ValueError("Require a single identified provider")
    return StringIO(data.to_csv(index=False))


def inference_frame(prices, bundle, cutoff, chain=None):
    columns = bundle["probability_model"]["features"]
    config = dict(bundle.get("config", {}))
    if config.get("target", "open_to_close") != "open_to_close":
        raise LiveDataError("Daily operational target must be open to close")
    if not columns:
        return pd.DataFrame(index=prices.index)
    try:
        if not prices.index.is_unique or not prices.index.is_monotonic_increasing:
            raise ValueError("Unordered or duplicate inputs")
        p = read_prices(
            StringIO(prices.rename_axis("date").reset_index().to_csv(index=False))
        )
        validate_sessions(p, as_of=cutoff)
        if set(columns).issubset(PRICE):
            frame = price_features(p)
        else:
            if not all(
                c in PRICE
                or c.startswith(("pattern_", "technical_", "regime_", "options_"))
                for c in columns
            ):
                raise ValueError("Unsupported input")
            config.pop("comparison_groups", None)
            config.pop("context", None)
            options = None
            if any(c.startswith("options_") for c in columns):
                options = available_chain(chain, p, cutoff)
            frame, _, _ = build_frame(p, options, config=config)
        selected = frame[columns]
        if (
            selected.empty
            or selected.index[-1] != p.index[-1]
            or not np.isfinite(selected.iloc[-1]).all()
        ):
            raise ValueError("Missing latest row or nonfinite feature")
        return selected
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        OSError,
        AttributeError,
    ) as exc:
        raise LiveDataError(
            "Missing or invalid additional live features. Forecast paused."
        ) from exc
