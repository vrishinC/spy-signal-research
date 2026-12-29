"""Daily indicators; all rolling windows end at the current completed session."""
import numpy as np
import pandas as pd


def indicators(p):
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
    return f.replace([np.inf,-np.inf], np.nan)
