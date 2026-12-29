import pandas as pd


def regimes(p):
    c=p.close
    slope=c.rolling(50).mean().pct_change(10, fill_method=None)
    vol=c.pct_change(fill_method=None).rolling(20).std()
    cutoff=vol.shift().rolling(252,min_periods=60).median()
    valid=slope.notna()&cutoff.notna()
    f=pd.DataFrame({'bull_trend':(slope>.01).astype(float),
                    'bear_trend':(slope<-.01).astype(float),
                    'sideways':(slope.abs()<=.01).astype(float),
                    'high_volatility':(vol>cutoff).astype(float),
                    'low_volatility':(vol<=cutoff).astype(float)},index=p.index)
    return f.where(valid, axis=0)
