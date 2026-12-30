"""SPY pattern event study. Only completed bars may enter the detectors."""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd
import pandas_market_calendars as mcal
from scipy.stats import norm

from .chart_patterns import PatternConfig, patterns
from .data_loader import load_prices
from .market_regimes import regimes

CONTINUOUS = {
    "support_distance", "resistance_distance", "gap", "breakout_strength",
    "high_slope", "low_slope", "trend_slope", "last_swing_high", "last_swing_low",
    "pattern_age", "upper_wick_body", "lower_wick_body",
}


def events(frame):
    """A new event requires a known preceding inactive bar."""
    flags = frame.drop(columns=list(CONTINUOUS))
    return (flags.eq(1) & flags.shift().eq(0)), flags.notna() & flags.shift().notna()


def detection_chart(prices, pattern_name, config=PatternConfig()):
    """For daily session labels. Use the actual close as the signal timestamp."""
    import plotly.graph_objects as go

    f = patterns(prices, config)
    signal = events(f)[0][pattern_name]
    t = mcal.get_calendar("NYSE").schedule(prices.index.min(), prices.index.max())
    dates = t.loc[prices.index, "market_close"]
    fig = go.Figure(go.Candlestick(x=dates, open=prices.open, close=prices.close,
                                  high=prices.high, low=prices.low, name="SPY"))
    for name in ("support", "resistance"):
        fig.add_scatter(x=dates, y=prices.close/(1+f[name+"_distance"]), name=name)
    fig.add_scatter(x=dates, y=prices.close.rolling(20).mean(), name="SMA 20")
    fig.add_scatter(x=dates[signal], y=prices.close[signal], mode="markers",
                    marker=dict(symbol="diamond", size=11), name=pattern_name)
    return fig.update_layout(title="First confirmation at session close (UTC)")


def event_log(prices, config=PatternConfig()):
    """Daily bar completion is the earliest possible timestamp, before vendor delay."""
    signal = events(patterns(prices, config))[0]
    dates = mcal.get_calendar("NYSE").schedule(prices.index.min(), prices.index.max())
    i, j = np.where(signal)
    typical = prices.volume.rolling(20).mean().replace(0, np.nan)
    return pd.DataFrame(dict(
        confirmed_utc=dates.loc[prices.index[i], "market_close"].array,
        detector=signal.columns[j],
        volume_strength=(prices.volume/typical).iloc[i].to_numpy(),
    ))


def _estimate(x, y, lag=10):
    """Difference in proportions with Bartlett HAC on calendar-ordered scores."""
    n = x.sum()
    m = len(x)-n
    a, b = y[x].mean(), y[~x].mean()
    scores = np.where(x, (y-a)/n, -(y-b)/m)
    var = scores @ scores
    for k in range(1, lag+1):
        var += 2*(1-k/(lag+1))*(scores[k:] @ scores[:-k])
    se = np.sqrt(max(var, 0))
    if se <= 0:
        return np.nan, np.nan, np.nan
    return a-b-1.96*se, a-b+1.96*se, 2*norm.sf(abs(a-b)/se)


def study(prices, windows=(20, 40, 50)):
    """Exploratory screen, one primary test per detector and lookback."""
    r = (prices.close/prices.open-1).shift(-1)
    regimes_frame = regimes(prices)
    midpoint = prices.index[len(prices)//2]
    groups = {"all": r.notna(), "early": prices.index < midpoint,
              "late": prices.index >= midpoint, **regimes_frame.eq(1).to_dict("series")}
    rows = []
    for window in windows:
        starts, known = events(patterns(prices, PatternConfig(window)))
        for name in starts:
            for group, mask in groups.items():
                dates = known[name] & mask & r.notna()
                x = starts.loc[dates, name].to_numpy()
                returns = r.loc[dates].to_numpy()
                y = (returns > 0).astype(float)
                n = int(x.sum())
                row = dict(pattern=name, lookback=window, group=group, n=n,
                           eligible=len(x), mean_return=returns[x].mean() if n else np.nan,
                           up=y[x].mean() if n else np.nan,
                           other_up=y[~x].mean() if len(x)>n else np.nan)
                if group == "all" and min(n, len(x)-n) >= 30:
                    row["low"], row["high"], row["p"] = _estimate(x, y)
                rows.append(row)
    df = pd.DataFrame(rows).reindex(columns=[
        "pattern", "lookback", "group", "n", "eligible", "mean_return",
        "up", "other_up", "low", "high", "p",
    ])
    # Count even sparse hypotheses in the family.
    df["bonferroni"] = (df.p*df.group.eq("all").sum()).clip(upper=1)
    return df


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prices", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--chart", default="range_breakout")
    args = parser.parse_args()
    p = load_prices(args.prices, calendar="NYSE")
    args.out.mkdir(parents=True, exist_ok=False)
    study(p).to_csv(args.out/"study.csv", index=False)
    event_log(p).to_csv(args.out/"events.csv", index=False)
    detection_chart(p, args.chart).write_html(args.out/"detections.html")
