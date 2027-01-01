"""Completed-bar SPY research features. No labels, fitted scalers or live writes.

Input must be the validated regular five-minute bar-end prefix from tv_data.
For recorded inference pass as_of explicitly. Without it the calculation is a
reconstruction on the exchange clock, not proof of historical availability.
"""

import numpy as np
import pandas as pd

from .chart_patterns import patterns
from .technical_indicators import indicators
from .tv_data import ET, OHLCV

CORE = ["ret_1", "ret_3", "ret_6", "ret_12"]
EMA = (9, 21, 50, 200)
SIGNALS = [
    "bull_flag",
    "bear_flag",
    "failed_breakout",
    "failed_breakdown",
    "double_top",
    "double_bottom",
    "trend_reversal",
    "higher_highs",
    "lower_lows",
    "support_distance",
    "resistance_distance",
]
GROUPS = {
    "core": CORE,
    "trend": [
        *(f"ema_gap_{n}" for n in EMA),
        *(f"ema_slope_{n}" for n in EMA),
        "ema_cross",
        "vwap_gap",
        "adx",
        "trend_sign",
    ],
    "momentum": ["rsi", "macd", "macd_hist", "roc_10"],
    "volume": [
        "volume_ratio",
        "volume_acceleration",
        "obv_flow",
        "volume_confirmation",
    ],
    "volatility": [
        "atr_pct",
        "realized_volatility",
        "bollinger_width",
        "volatility_ratio",
        "volatility_change",
    ],
    "patterns": ["breakout", "breakdown", *SIGNALS],
}
COLUMNS = sum(GROUPS.values(), [])


def build(frame, *, as_of=None):
    """No inferred future candles, no backfill, and no label columns."""
    if frame.empty:
        return pd.DataFrame(index=frame.index, columns=COLUMNS, dtype=float)
    idx = frame.index
    if (
        not isinstance(idx, pd.DatetimeIndex)
        or idx.tz is None
        or not idx.is_unique
        or not idx.is_monotonic_increasing
    ):
        raise ValueError("Require chronological, timezone-aware, unique bar ends")
    if as_of is not None:
        cutoff = pd.Timestamp(as_of)
        if pd.isna(cutoff) or cutoff.tz is None or "available" not in frame:
            raise ValueError(
                "Recorded calculation requires an aware cutoff and receipts"
            )
        available = pd.DatetimeIndex(frame.available)
        if (
            available.tz is None
            or available.hasnans
            or (available < idx).any()
            or (available > cutoff).any()
        ):
            raise ValueError("Invalid or late bar receipt")
    p = frame[OHLCV].astype(float)
    if not (
        np.isfinite(p.to_numpy()).all()
        and (p.volume >= 0).all()
        and (p.low > 0).all()
        and (p.high >= p[["open", "close"]].max(axis=1)).all()
        and (p.low <= p[["open", "close"]].min(axis=1)).all()
    ):
        raise ValueError("Invalid OHLCV")
    c, v = p.close, p.volume
    days = idx.tz_convert(ET).normalize()
    local = idx.tz_convert(ET)
    # A missing opening bar would silently change the session VWAP.
    seq = p.groupby(days).cumcount() + 1
    complete = (local.hour * 60 + local.minute == 570 + 5 * seq) & (local.second == 0)
    f = pd.DataFrame(index=idx)
    for n in (1, 3, 6, 12):
        f[f"ret_{n}"] = c.pct_change(n, fill_method=None)
    ind = indicators(p)
    for n in EMA:
        avg = c.ewm(span=n, min_periods=n, adjust=False).mean()
        f[f"ema_gap_{n}"] = c / avg - 1
        f[f"ema_slope_{n}"] = avg.pct_change(5, fill_method=None) / 5
    spread = f.ema_gap_21 - f.ema_gap_9
    f["ema_cross"] = ((spread > 0) & (spread.shift() <= 0)).astype(float) - (
        (spread < 0) & (spread.shift() >= 0)
    ).astype(float)
    f["ema_cross"] = f.ema_cross.where(spread.shift().notna())
    notional = (((p.high + p.low + c) / 3) * v).groupby(days).cumsum()
    f["vwap_gap"] = (
        c * v.groupby(days).cumsum() / notional.replace(0, np.nan) - 1
    ).where(complete)
    f["adx"] = ind.adx_14
    f["trend_sign"] = (
        np.sign(spread)
        .where((spread * f.ema_slope_21 > 0) & (f.adx >= 20), 0.0)
        .where(f.adx.notna() & f.ema_slope_21.notna())
    )
    f["rsi"] = ind.rsi_14
    f["macd"] = ind.macd
    f["macd_hist"] = ind.macd_hist
    f["roc_10"] = ind.roc_10
    f["volume_ratio"] = ind.relative_volume_20
    f["volume_acceleration"] = v.diff().diff() / v.rolling(20).mean().replace(0, np.nan)
    f["obv_flow"] = ind.obv_flow_20
    f["volume_confirmation"] = (
        f.volume_ratio.ge(1.2).astype(float).where(f.volume_ratio.notna())
    )
    f["atr_pct"] = ind.atr_14_pct
    rv = ind.realized_volatility_20
    f["realized_volatility"] = rv
    f["bollinger_width"] = ind.bollinger_width
    f["volatility_ratio"] = rv / rv.shift().rolling(78).median().replace(0, np.nan)
    f["volatility_change"] = rv / rv.shift(20).replace(0, np.nan)
    flags = patterns(p)
    f["breakout"] = flags.range_breakout
    f["breakdown"] = flags.range_breakdown
    f[SIGNALS] = flags[SIGNALS]
    return f[COLUMNS].replace([np.inf, -np.inf], np.nan)


def _classify(trend, ratio, change):
    return (
        None
        if pd.isna(trend)
        else "Bullish trending"
        if trend > 0
        else "Bearish trending"
        if trend < 0
        else "Sideways",
        None
        if pd.isna(ratio)
        else "High volatility"
        if ratio > 1
        else "Low volatility",
        None
        if pd.isna(change)
        else "Volatility expansion"
        if change > 1.2
        else "Volatility contraction"
        if change < 0.8
        else None,
    )


def regime_table(features):
    columns = ["trend_sign", "volatility_ratio", "volatility_change"]
    return pd.DataFrame(
        [
            _classify(*row)
            for row in features[columns].itertuples(index=False, name=None)
        ],
        index=features.index,
        columns=["trend", "volatility", "change"],
    )


def regime(features):
    if features.empty:
        return []
    row = features.iloc[-1]
    return [
        s
        for s in _classify(row.trend_sign, row.volatility_ratio, row.volatility_change)
        if s
    ]


def evidence(features):
    if features.empty:
        return {}
    row = features.iloc[-1]
    keys = [
        "ema_gap_9",
        "ema_gap_21",
        "ema_slope_21",
        "adx",
        "realized_volatility",
        "volatility_ratio",
        "volatility_change",
    ]
    return {key: float(row[key]) for key in keys if pd.notna(row[key])}
