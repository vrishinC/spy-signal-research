"""Retrospective options diagnostics. No inference of ownership or trade direction."""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from direction_model import PRICE, chain_features, normalized_chain, price_features
from .data_loader import load_prices

TENORS = ["0d", "1_7d", "8_30d", "31d_plus"]


def surface(path, prices, *, cutoff=None):
    """Return observed smile points and sample aggregates, never interpolated."""
    d = normalized_chain(path, prices, cutoff=cutoff)
    d["tenor"] = pd.cut(d.dte, [-1, 0, 7, 30, np.inf], labels=TENORS)
    d["moneyness"] = d.strike / d.spot
    d["spread"] = d.ask - d.bid
    if "open_interest" not in d:
        d["open_interest"] = np.nan
    if "gamma" not in d:
        d["gamma"] = np.nan
    # Long-holder equivalents under a standard 100-share deliverable.
    d["delta_shares"] = d.delta * d.open_interest * 100
    d["gamma_shares_1pct"] = d.gamma * d.open_interest * 100 * d.spot * 0.01
    keys = ["date", "tenor"]
    groups = d.groupby(keys, observed=True)
    out = groups.agg(
        contracts=("strike", "size"),
        volume=("volume", "sum"),
        median_spread=("spread", "median"),
        median_relative_spread=("rel_spread", "median"),
        shortest_dte=("dte", "min"),
    )
    for field in ["open_interest", "delta_shares", "gamma_shares_1pct"]:
        out[field] = groups[field].sum().where(groups[field].count() == out.contracts)
    for field in ["volume", "open_interest"]:
        by_side = d.groupby(keys + ["type"], observed=True)[field].sum(min_count=1)
        sides = by_side.unstack("type").reindex(columns=["put", "call"])
        out[f"put_call_{field}"] = (sides.put / sides.call.replace(0, np.nan)).where(
            out[field].notna()
        )
        strikes = d.groupby(keys + ["strike"], observed=True)[field].sum(min_count=1)
        share = strikes / out[field].replace(0, np.nan)
        out[f"{field}_strike_hhi"] = share.pow(2).groupby(level=keys, observed=True).sum(min_count=1)
    index = pd.MultiIndex.from_product([prices.index, TENORS], names=keys)
    out = out.reindex(index)
    by_tenor = out.groupby(level="tenor")
    out["oi_change"] = by_tenor.open_interest.diff()
    out["relative_volume"] = out.volume / by_tenor.volume.transform(
        lambda x: x.shift().rolling(20, min_periods=10).median().replace(0, np.nan)
    )
    return d, out


def iv_history(d, prices):
    """Trailing rank and percentile use 252 consecutive underlying sessions."""
    study = d[d.dte.between(7, 90)]
    f = chain_features(None, prices, eligible=study)
    iv = f.atm_iv_30
    window = iv.rolling(252)
    f["iv_rank"] = (iv - window.min()) / (window.max() - window.min()).replace(0, np.nan)
    f["iv_percentile"] = window.rank(method="average", pct=True)
    f["iv_minus_realized"] = iv - prices.close.pct_change(fill_method=None).rolling(20).std() * np.sqrt(252)
    f["move_fraction_30d"] = iv * np.sqrt(30 / 365)
    f["variance_spread"] = iv**2 - (iv - f.iv_minus_realized) ** 2
    return f


def ablations(features, prices):
    """Exploratory single additions. One-session delay, expanding and purged."""
    base = price_features(prices)
    results = {}
    for name in features:
        f = base.join(features[[name]].shift(1)).dropna()
        if len(f) < 400:
            continue
        deltas = []
        for start in range(300, len(f), 63):
            test = f.iloc[start : start + 63]
            train = f.loc[f.target_date < test.index[0]]
            losses = []
            for cols in [PRICE, PRICE + [name]]:
                penalty = {"alpha": 100.0} if "alpha" in LogisticRegression().get_params() else {"C": .01}
                model = make_pipeline(StandardScaler(), LogisticRegression(**penalty))
                model.fit(train[cols], train.target)
                prob = model.predict_proba(test[cols])[:, 1].clip(1e-12, 1 - 1e-12)
                losses.append(-np.where(test.target == 1, np.log(prob), np.log1p(-prob)))
            deltas.extend(losses[1] - losses[0])
        # Circular moving blocks of 20 consecutive matched observations.
        diff = np.asarray(deltas)
        rng = np.random.default_rng(42)
        starts = rng.integers(0, len(diff), size=(4000, (len(diff) + 19) // 20))
        indices = (starts[:, :, None] + np.arange(20)) % len(diff)
        means = diff[indices.reshape(4000, -1)[:, : len(diff)]].mean(axis=1)
        null = np.abs(means - diff.mean())
        p = (1 + int(np.sum(null >= abs(diff.mean())))) / (1 + len(means))
        results[name] = dict(n=len(diff), change=round(float(diff.mean()), 7),
                             ci95=np.quantile(means, [.025, .975]).round(7).tolist(), p=p)
    for row in results.values():
        row["bonferroni"] = min(1.0, row["p"] * len(results))
    return results


def audit(prices_path, chain_path):
    prices = load_prices(prices_path, calendar="NYSE")
    d, panel = surface(chain_path, prices)
    daily = iv_history(d, prices)
    wide = panel.unstack()
    wide.columns = ["_".join(key) for key in wide.columns]
    predictors = daily.join(wide)
    return dict(
        rows=len(d),
        sessions=d.date.nunique(),
        coverage=d.groupby("tenor", observed=False).date.nunique().to_dict(),
        spread=d.groupby("tenor", observed=False).rel_spread.median().dropna().to_dict(),
        counts=daily.count().to_dict(),
        exploratory=ablations(predictors, prices),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prices", type=Path)
    parser.add_argument("chain", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.prices, args.chain), indent=2, allow_nan=False))
