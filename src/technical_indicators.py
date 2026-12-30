"""Completed-bar indicators; all rolling windows end at the current completed session."""
import numpy as np
import pandas as pd


def indicators(p):
    if not p.index.is_unique or not p.index.is_monotonic_increasing:
        raise ValueError("Expected unique chronological bars")
    c, h, l, v = p.close, p.high, p.low, p.volume
    f = pd.DataFrame(index=p.index)
    change = c.diff()
    gain = change.clip(lower=0).ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    loss = (-change.clip(upper=0)).ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    f['rsi_14'] = (100-100/(1+gain/loss.replace(0, np.nan))).where(loss.ne(0), 100).where(gain.ne(0) | loss.ne(0), 50)
    ema12, ema26 = [c.ewm(span=k, adjust=False, min_periods=k).mean() for k in (12, 26)]
    macd = ema12-ema26
    f['macd'] = macd/c
    f['macd_hist'] = (macd-macd.ewm(span=9, adjust=False, min_periods=9).mean())/c
    mean, sd = c.rolling(20).mean(), c.rolling(20).std()
    f['bollinger_z'] = (c-mean)/sd.replace(0, np.nan)
    f['bollinger_width'] = 4*sd/mean
    tr = pd.concat([h-l, (h-c.shift()).abs(), (l-c.shift()).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    f['atr_14_pct'] = atr/c
    up, down = h.diff(), -l.diff()
    plus = up.where((up>down) & (up>0), 0.)
    minus = down.where((down>up) & (down>0), 0.)
    pdi = 100*plus.ewm(alpha=1/14, adjust=False, min_periods=14).mean()/atr
    mdi = 100*minus.ewm(alpha=1/14, adjust=False, min_periods=14).mean()/atr
    f['adx_14'] = (100*(pdi-mdi).abs()/(pdi+mdi).replace(0,np.nan)).ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    obv = (np.sign(change).fillna(0)*v).cumsum()
    f['obv_flow_20'] = obv.diff(20)/v.rolling(20).sum().replace(0, np.nan)
    for k in (10,20,50):
        sma = c.rolling(k).mean()
        f[f'sma_gap_{k}'] = c/sma-1
        f[f'sma_slope_{k}'] = sma.pct_change(5, fill_method=None)/5
        f[f'ema_gap_{k}'] = c/c.ewm(span=k, adjust=False, min_periods=k).mean()-1
        f[f'roc_{k}'] = c.pct_change(k, fill_method=None)
    volume = v.rolling(20).sum().replace(0,np.nan)
    typical = (c+h+l)/3
    f['vwap_20'] = (typical*v).rolling(20).sum()/volume
    f['vwap_gap_20'] = c/f.vwap_20-1
    f['relative_volume_20'] = 20*v/volume
    f['realized_volatility_20'] = c.pct_change(fill_method=None).rolling(20).std()
    f['momentum_10'] = c.diff(10)
    return f.replace([np.inf,-np.inf], np.nan)


def completed_bars(bars, interval, as_of):
    """Aggregate a contiguous NYSE series of end-stamped regular five-minute bars.

    The caller must supply only observations received by as_of. Short final
    buckets end at the actual exchange close. Partial buckets are dropped.
    """
    import pandas_market_calendars as mcal

    widths = {"5min": 5, "15min": 15, "30min": 30, "1h": 60, "daily": 390}
    if interval not in (*widths, "weekly"):
        raise ValueError("Unsupported timeframe")
    cutoff = pd.Timestamp(as_of)
    if cutoff.tzinfo is None or bars.index.tz is None or pd.isna(cutoff):
        raise ValueError("Require timezone-aware close instants and cutoff")
    if not bars.index.is_unique or not bars.index.is_monotonic_increasing:
        raise ValueError("Expected unique chronological bars")
    aggregate = dict(open="first", high="max", low="min", close="last", volume="sum")
    p = bars.loc[bars.index <= cutoff, list(aggregate)].tz_convert("UTC")
    if p.empty:
        return p
    if (not np.isfinite(p.to_numpy()).all() or (p.volume < 0).any()
            or (p.low <= 0).any() or (p.high < p[["open", "close"]].max(axis=1)).any()
            or (p.low > p[["open", "close"]].min(axis=1)).any()):
        raise ValueError("Invalid bar")
    weeks = p.index.tz_convert("America/New_York").tz_localize(None).to_period("W-FRI")
    schedule = mcal.get_calendar("NYSE").schedule(weeks[0].start_time, weeks[-1].end_time)
    ends = []
    buckets = []
    weekly = schedule.groupby(schedule.index.to_period("W-FRI")).market_close.transform("max")
    for day, (opened, closed) in schedule[["market_open", "market_close"]].iterrows():
        tick = pd.date_range(opened, closed, freq="5min", inclusive="right")
        ends.extend(tick)
        if interval == "weekly":
            buckets.extend([weekly.loc[day]]*len(tick))
        else:
            buckets.extend(min(opened+(t-opened).ceil(f"{widths[interval]}min"), closed)
                           for t in tick)
    keys = pd.Series(buckets, index=pd.DatetimeIndex(ends), name="bar_end")
    expected = keys.loc[p.index[0]:p.index[-1]]
    if not expected.index.equals(p.index):
        raise ValueError("Missing or non-session five-minute bar")
    complete = expected.value_counts().eq(keys.value_counts())
    return p.groupby(expected).agg(aggregate).loc[lambda x: complete.reindex(x.index)]
