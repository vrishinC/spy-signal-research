"""Chart studies use the same completed-bar formulas as research.

Historical price studies are reconstructions on the exchange clock. Ledger
events use receipt/issue time. Replay callers must pass an eligible prefix.
"""

import numpy as np
import pandas as pd
from .technical_indicators import indicators
from .chart_patterns import patterns
from .tv_data import calendar, candles, epoch, points, WIDTHS, ET

OVERLAYS = [
    *(f"SMA {i}" for i in (10, 20, 50, 100, 200)),
    *(f"EMA {i}" for i in (9, 21, 50, 200)),
    "VWAP",
    "Bollinger Bands",
    "ATR bands",
    "Support",
    "Resistance",
    "Trend line",
    "Price channel",
    "Previous high",
    "Previous low",
    "Previous close",
    "Opening high",
    "Opening low",
    "Custom SMA",
    "Custom EMA",
]
PANELS = [
    "Volume",
    "Relative volume",
    "RSI",
    "MACD",
    "MACD histogram",
    "ATR",
    "ADX",
    "OBV",
    "Realized volatility",
    "Probability",
]
PATTERNS = """bull_flag bear_flag bullish_pennant bearish_pennant ascending_triangle descending_triangle symmetrical_triangle consolidation trend_channel double_top double_bottom triple_top triple_bottom head_shoulders inverse_head_shoulders rising_wedge falling_wedge range_breakout range_breakdown failed_breakout failed_breakdown support_retest resistance_retest higher_highs lower_highs higher_lows lower_lows trend_reversal trendline_break_up trendline_break_down gap_continuation gap_reversal doji hammer shooting_star bullish_engulfing bearish_engulfing inside_bar outside_bar cup_handle""".split()
PALETTE = ["#62ccff", "#ffc671", "#c69bff", "#77e5b6", "#f998ad", "#44dcd0", "#feaf63"]
PARAMETERS = {
    "RSI": "Wilder α 1/14",
    "MACD": "EMA 12, 26, signal 9",
    "MACD histogram": "12, 26, 9",
    "ATR": "Wilder α 1/14",
    "ADX": "14 + 14",
    "OBV": "signed volume from first bar",
    "Realized volatility": "20 bars, % per bar",
    "Relative volume": "20 bars, × mean",
    "VWAP": "HLC3, session reset",
    "Bollinger Bands": "SMA 20 ± 2 sample SD",
    "ATR bands": "SMA 20 ± 2 ATR(14)",
    "Trend line": "40-bar regression endpoint",
    "Price channel": "20 bars",
    "Support": "prior 40 bars",
    "Resistance": "prior 40 bars",
}


def studies(f, timeframe, period=34):
    c, h, l, v = f.close, f.high, f.low, f.volume
    ref = indicators(f)

    def ema(n):
        return c.ewm(span=n, adjust=False, min_periods=n).mean()

    s = {f"SMA {n}": c.rolling(n).mean() for n in [10, 20, 50, 100, 200]}
    s.update({f"EMA {n}": ema(n) for n in [9, 21, 50, 200]})
    atr = ref.atr_14_pct * c
    macd = ref.macd * c
    hist = ref.macd_hist * c
    width = 2 * c.rolling(20).std()
    weights = np.arange(40) - 19.5
    fit = 1 / 40 + weights * 19.5 / (weights @ weights)
    s.update(
        {
            "Custom SMA": c.rolling(period).mean(),
            "Custom EMA": ema(period),
            "Bollinger Bands": (s["SMA 20"] + width, s["SMA 20"] - width),
            "ATR bands": (s["SMA 20"] + 2 * atr, s["SMA 20"] - 2 * atr),
            "Support": l.shift().rolling(40).min(),
            "Resistance": h.shift().rolling(40).max(),
            "Trend line": c.rolling(40).apply(lambda x: x @ fit, raw=True),
            "Price channel": (h.rolling(20).max(), l.rolling(20).min()),
            "Relative volume": ref.relative_volume_20,
            "RSI": ref.rsi_14,
            "MACD": (macd, macd - hist),
            "MACD histogram": hist,
            "ATR": atr,
            "ADX": ref.adx_14,
            "OBV": (np.sign(c.diff()).fillna(0) * v).cumsum(),
            "Realized volatility": 100 * ref.realized_volatility_20,
            "Volume": v,
        }
    )
    if timeframe == "1W" or f.empty:
        return s
    days = f.index.tz_convert(ET).tz_localize(None).normalize()
    sched = calendar(str(days[0].date()), str(days[-1].date()))

    def on_day(d):
        return pd.Series(d.reindex(days).to_numpy(), index=f.index)

    daily = f.groupby(days).agg(dict(high="max", low="min", close="last"))
    if timeframe in WIDTHS:
        n = WIDTHS[timeframe]
        expected = np.ceil(
            (sched.market_close - sched.market_open) / pd.Timedelta(minutes=n)
        )
        daily = daily.loc[f.groupby(days).size().eq(expected.reindex(daily.index))]
        first = on_day(sched.market_open)
        elapsed = (f.index - first) / pd.Timedelta(minutes=1)
        valid = (f.groupby(days).cumcount() + 1).eq(np.ceil(elapsed / n))
        s["VWAP"] = (
            ((c + h + l) * v / 3).groupby(days).cumsum()
            / v.groupby(days).cumsum().replace(0, np.nan)
        ).where(valid)
        if n <= 30:
            for name, seq, op in [
                ("Opening high", h, "max"),
                ("Opening low", l, "min"),
            ]:
                eligible = elapsed.le(30)
                value = seq.where(eligible).groupby(days).transform(op)
                complete = eligible.groupby(days).transform("sum").eq(30 // n)
                s[name] = value.where(elapsed.ge(30) & complete)
    for name in ["high", "low", "close"]:
        s["Previous " + name] = on_day(daily[name].reindex(sched.index).shift())
    return s


def detect(f):
    raw = patterns(f)
    pole = f.close.shift(10) / f.close.shift(20) - 1
    raw["bullish_pennant"] = raw.pennant * (pole > 0)
    raw["bearish_pennant"] = raw.pennant * (pole < 0)
    for name, level, price, trigger, sign in [
        (
            "support_retest",
            f.high.shift().rolling(40).max(),
            f.low,
            raw.range_breakout,
            1,
        ),
        (
            "resistance_retest",
            f.low.shift().rolling(40).min(),
            f.high,
            raw.range_breakdown,
            -1,
        ),
    ]:
        boundary = level.where(trigger.eq(1)).shift().ffill(limit=4)
        raw[name] = (
            (
                (price / boundary - 1).abs().le(0.015)
                & ((f.close - boundary) * sign >= 0)
            )
            .astype(float)
            .where(raw.range_breakout.notna())
        )
    return raw


def onsets(raw, name):
    flag = raw[name].eq(1)
    return flag & ~flag.shift(fill_value=False)


def describe_pattern(f, raw, name, t):
    """One subsequent bar per observation, censored at the displayed cutoff."""
    seen = f.loc[:t]
    i = len(seen) - 1
    length = (
        1
        if name in ("hammer", "doji", "shooting_star")
        else 2
        if name.endswith(("_bar", "engulfing")) or name.startswith("gap_")
        else 21
        if name.endswith("_flag")
        else 41
    )
    start = seen.index[max(0, i - length + 1)]
    prior = seen.iloc[-41:-1]
    upper = float(prior.high.max())
    lower = float(prior.low.min())
    vol = (
        seen.volume.iloc[-1] / seen.volume.tail(20).mean()
        if seen.volume.tail(20).mean()
        else None
    )
    flags = onsets(raw.loc[:t], name)
    sample = seen.close.pct_change(fill_method=None).shift(-1).loc[flags].dropna()
    n = len(sample)
    stats = {"Occurrences through confirmation": int(flags.sum()), "Matured": n}
    if n:
        p = (sample > 0).mean()
        m = (p + 1.96**2 / (2 * n)) / (1 + 1.96**2 / n)
        d = 1.96 * np.sqrt(p * (1 - p) / n + 1.96**2 / (4 * n * n)) / (1 + 1.96**2 / n)
        stats.update(
            {
                "Next bar mean": f"{sample.mean():+.3%}",
                "Next bar up": f"{p:.1%}",
                "95% Wilson range (descriptive)": f"{m - d:.1%} – {m + d:.1%}",
            }
        )
    return {
        "Study": name.replace("_", " ").title(),
        "Window starts": start.isoformat(),
        "Confirmed at bar close (reconstructed)": t.isoformat(),
        "Source available": str(seen.get("available", seen.index).max()),
        "Prior 40-bar high / low": f"{upper:.2f} / {lower:.2f}",
        "Strength · absolute bar return": f"{abs(seen.close.iloc[-1] / seen.close.iloc[-2] - 1):.3%}",
        "Volume / trailing mean": f"{vol:.2f}×" if vol is not None else "Unavailable",
        "Volume ≥ 1.2×": bool(raw.at[t, "volume_confirmation"])
        if pd.notna(raw.at[t, "volume_confirmation"])
        else None,
        **stats,
    }


def pattern_events(f, raw, names, start):
    events, zones = [], []
    for name in names:
        times = f.index[onsets(raw, name) & (f.index >= start)]
        for t in times:
            i = f.index.get_loc(t)
            label = name.replace("_", " ").title()
            stamp = epoch(t)
            events.append(
                dict(
                    id=f"pattern:{name}:{stamp}",
                    time=stamp,
                    kind="pattern",
                    name=label,
                    detail=f"Bar-close reconstruction · {t.isoformat()} · inspect study below",
                )
            )
            if (
                name.endswith(("_bar", "engulfing"))
                or name.startswith("gap_")
                or name in ("doji", "hammer", "shooting_star")
            ):
                continue
            lookback = 10 if name.endswith("_flag") else 40
            p = f.iloc[i - lookback : i]
            a, b = float(p.high.max()), float(p.low.min())
            end_a, end_b = a, b
            if name.endswith(("triangle", "wedge", "channel", "flag", "pennant")):
                x = np.arange(len(p))

                def edge(series, fn):
                    slope = np.polyfit(x, series, 1)[0]
                    first = fn(series.to_numpy() - slope * x)
                    return float(first), float(first + slope * len(p))

                a, end_a = edge(p.high, max)
                b, end_b = edge(p.low, min)
            left = max(start, p.index[0])
            u = (f.index.get_loc(left) - i + lookback) / lookback
            if t > left:
                zones.append(
                    dict(
                        start=epoch(left),
                        end=stamp,
                        high=a + (end_a - a) * u,
                        low=b + (end_b - b) * u,
                        endHigh=end_a,
                        endLow=end_b,
                        label=f"{label} · confirmed {t:%m/%d %H:%M} UTC",
                        color="#a990ff",
                    )
                )
    return events, zones


def build_payload(
    frame,
    timeframe="5m",
    *,
    overlays=("EMA 9", "EMA 21"),
    panels=("RSI",),
    pattern_names=(),
    identity="spy",
    timezone=ET,
    symbol="SPY",
    start=None,
    period=34,
    height=520,
    reset=0,
    values=None,
    raw=None,
):
    visible = frame.loc[start:] if start is not None else frame
    out = dict(
        id=identity,
        candles=candles(visible),
        lines=[],
        events=[],
        zones=[],
        symbol=symbol,
        timeframe=timeframe,
        timezone=timezone,
        height=height,
        reset=reset,
        volume="Volume" in panels,
    )
    if visible.empty:
        return out
    if values is None:
        values = studies(frame, timeframe, period)
    for i, name in enumerate([*overlays, *panels]):
        if name not in values or name == "Volume":
            continue
        series = values[name]
        parts = series if isinstance(series, tuple) else (series,)
        for j, part in enumerate(parts):
            title = (
                name
                if len(parts) == 1
                else ("MACD signal" if j else "MACD")
                if name == "MACD"
                else name + (" – low" if j else " – high")
            )
            out["lines"].append(
                dict(
                    name=title,
                    pane="price"
                    if name in OVERLAYS
                    else name.removesuffix(" histogram"),
                    kind="histogram"
                    if name in ["MACD histogram", "Relative volume"]
                    else "line",
                    color=PALETTE[(i + j) % len(PALETTE)],
                    data=points(part.loc[visible.index]),
                )
            )
    if pattern_names:
        events, zones = pattern_events(
            frame,
            raw if raw is not None else detect(frame),
            pattern_names,
            visible.index[0],
        )
        out.update(events=events, zones=zones)
    return out


def add_sessions(out, visible, timeframe):
    if timeframe in WIDTHS:
        sched = calendar(str(visible.index[0].date()), str(visible.index[-1].date()))
        for row in sched.itertuples():
            for kind, t in (("open", row.market_open), ("close", row.market_close)):
                if (
                    visible.index[0] - pd.Timedelta(minutes=WIDTHS[timeframe])
                    <= t
                    <= visible.index[-1]
                ):
                    out["events"].append(
                        dict(
                            id=f"session:{kind}:{epoch(t)}",
                            time=epoch(t),
                            kind=kind,
                            name=f"NYSE {kind}",
                            detail=t.isoformat(),
                        )
                    )
