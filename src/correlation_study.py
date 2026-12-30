"""Exploratory forward-return relationships and paired session inference."""

import numpy as np
import pandas as pd
from sklearn.feature_selection import mutual_info_regression

WINDOWS = (5, 10, 20, 60, 120, 252)


def holm(p):
    p = np.asarray(p, float)
    if not np.isfinite(p).all() or not ((0 <= p) & (p <= 1)).all():
        raise ValueError("Invalid p-value")
    order = np.argsort(p)
    out = np.empty_like(p)
    out[order] = np.minimum(
        1, np.maximum.accumulate(p[order] * np.arange(len(p), 0, -1))
    )
    return out


def bootstrap_means(x, block=21, draws=10000, seed=42):
    """Compute circular block resamples via vectorized cumulative sums."""
    x = np.asarray(x, float)
    n = len(x)
    if n < block or block < 1 or draws < 1 or not np.isfinite(x).all():
        raise ValueError("Invalid series or block length")
    count, tail = divmod(n, block)
    starts = np.random.default_rng(seed).integers(0, n, (draws, count + bool(tail)))
    c = np.cumsum(np.concatenate([np.zeros_like(x[:1]), x, x[:block]]), axis=0)
    full = c[block:] - c[:-block]
    sums = full[starts[:, :count]].sum(axis=1)
    if tail:
        sums += c[starts[:, -1] + tail] - c[starts[:, -1]]
    return sums / n


def interval(estimate, samples):
    low, high = np.quantile(samples, [0.025, 0.975])
    return dict(
        low=low,
        high=high,
        p=(1 + np.sum(abs(samples - estimate) >= abs(estimate))) / (len(samples) + 1),
    )


def corr(x, y):
    if len(x) < 10 or np.std(x) == 0 or np.std(y) == 0:
        return np.nan
    return np.corrcoef(x, y)[0, 1]


def relationship(data, name):
    """Test one preselected horizon. Other lags and regimes are descriptive."""
    part = data[[name, "forward", "SPY"]].dropna()
    x, y = part[name], part.forward
    if len(x) < 84 or x.nunique() < 2 or y.nunique() < 2:
        return None
    r = corr(x, y)
    a, b, c, d, e = bootstrap_means(np.column_stack((x, y, x * y, x * x, y * y))).T
    var = (d - a * a) * (e - b * b)
    valid = var > 0
    boots = (c[valid] - a[valid] * b[valid]) / np.sqrt(var[valid])
    if len(boots) < 9500:
        return None
    z = np.column_stack([np.ones(len(x)), part.SPY])
    residual = lambda v: v - z @ np.linalg.lstsq(z, v, rcond=None)[0]
    coef = np.linalg.lstsq(np.column_stack([z, x]), y, rcond=None)[0][-1]
    mi = mutual_info_regression(x.to_numpy()[:, None], y, random_state=42)[0]
    row = dict(
        feature=name,
        n=len(x),
        pearson=r,
        spearman=x.corr(y, method="spearman"),
        partial_spy=corr(residual(x), residual(y)),
        beta_given_spy=coef,
        mutual_information=mi,
        p_up_high=(y[x > x.median()] > 0).mean(),
        p_up_low=(y[x <= x.median()] > 0).mean(),
        **interval(r, boots),
    )
    for lag in (1, 5):
        row[f"lag_{lag}"] = data[name].shift(lag).corr(data.forward)
    for number, sub in enumerate(np.array_split(np.arange(len(part)), 3), 1):
        row[f"period_{number}"] = corr(x.iloc[sub], y.iloc[sub])
    for regime in data.filter(regex="^regime_"):
        sub = part.loc[data.loc[part.index, regime] == 1]
        row[regime + "_n"] = len(sub)
        row[regime] = corr(sub[name], sub.forward)
    return row


def screen(frame, prices, vix):
    """Rolling figures are contemporaneous, never shifted future correlations."""
    data = pd.DataFrame(index=prices.index)
    data["SPY"] = prices.close.pct_change(fill_method=None)
    for col in frame.filter(regex=r"^context_.*_return$"):
        data[col[8:-7]] = frame[col]
    data["VIX"] = vix.reindex(data.index).pct_change(fill_method=None)
    for col in (
        "options_atm_iv_30",
        "options_put_call_skew_25d",
        "options_log_put_call_volume",
    ):
        data[col + "_change"] = frame[col].reindex(data.index).diff()
    data["relative_volume"] = frame.volume_ratio_20
    features = list(data.columns[1:])
    heatmap = data.corr(min_periods=84)
    rolling = pd.concat(
        [
            data[features]
            .rolling(window)
            .corr(data.SPY)
            .rename_axis("date")
            .reset_index()
            .melt("date", var_name="feature", value_name="correlation")
            .dropna()
            .assign(window=window)
            for window in WINDOWS
        ],
        ignore_index=True,
    )
    data["forward"] = data.SPY.shift(-1)
    data = data.join(frame.filter(regex="^regime_"))
    data["regime_stress"] = data.SPY.rolling(20).std() > data.SPY.rolling(
        20
    ).std().shift().rolling(252).quantile(0.9)
    # Third Friday is a calendar proxy, not the actual expiration calendar.
    data["regime_third_friday"] = (
        (data.index.weekday == 4) & (data.index.day >= 15) & (data.index.day <= 21)
    )
    rows = [relationship(data, name) for name in features]
    table = pd.DataFrame([r for r in rows if r is not None])
    table["p_holm"] = holm(table.p)
    return table.sort_values("p"), rolling, heatmap
