"""Daily options-informed directional classifier; research only."""
from __future__ import annotations
import argparse
import json
import hashlib
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import RandomForestClassifier, HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (accuracy_score, balanced_accuracy_score, roc_auc_score,
                             brier_score_loss, log_loss)
from sklearn.model_selection import TimeSeriesSplit
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from joblib import dump

SEED = 42
PRICE = ["ret_1", "ret_5", "ret_20", "intraday_ret", "overnight_gap",
         "range_pct", "vol_10", "vol_20", "ma_gap_10", "ma_gap_50", "volume_ratio_20"]
CHAIN = ["log_put_call_volume", "atm_iv_30", "put_call_skew_25d",
         "iv_term_10_60", "median_rel_spread", "iv_change_5"]
VIX = ["vix_lag1", "vix_change_5_lag1"]
META = ["target", "next_return", "target_date"]


def read_prices(path):
    p = pd.read_csv(path)
    p.columns = p.columns.str.strip().str.lower()
    required = ["date", "open", "high", "low", "close", "volume"]
    if not set(required).issubset(p):
        raise ValueError(f"Prices require columns {required}")
    dates = pd.to_datetime(p["date"], errors="raise")
    if dates.isna().any() or dates.dt.tz is not None or not dates.equals(dates.dt.normalize()):
        raise ValueError("Use timezone-naive exchange session dates, not quote timestamps")
    p["date"] = dates
    p = p.set_index("date").sort_index()
    if not p.index.is_unique:
        raise ValueError("Duplicate price session")
    for c in required[1:]:
        p[c] = pd.to_numeric(p[c], errors="raise")
    if (not np.isfinite(p[required[1:]].to_numpy()).all()
        or (p[["open", "high", "low", "close"]] <= 0).any().any()
        or (p.volume < 0).any()
        or (p.high < p[["open","close","low"]].max(axis=1)).any()
        or (p.low > p[["open","close","high"]].min(axis=1)).any()):
        raise ValueError("Invalid OHLCV values")
    return p


def price_features(p):
    c, o, v = p.close, p.open, p.volume
    f = pd.DataFrame(index=p.index)
    for days in [1, 5, 20]:
        f[f"ret_{days}"] = c.pct_change(days, fill_method=None)
    f["intraday_ret"] = c / o - 1
    f["overnight_gap"] = o / c.shift(1) - 1
    f["range_pct"] = (p.high - p.low) / o
    for days in [10, 20]:
        f[f"vol_{days}"] = f.ret_1.rolling(days).std()
    for days in [10, 50]:
        f[f"ma_gap_{days}"] = c / c.rolling(days).mean() - 1
    f["volume_ratio_20"] = v / v.rolling(20).mean().replace(0, np.nan)
    # Construct targets on the COMPLETE session calendar before any merge/filter.
    f["next_return"] = (c / o - 1).shift(-1)
    f["target_date"] = pd.Series(p.index, index=p.index).shift(-1)
    f["target"] = np.where(f.next_return.notna(), (f.next_return > 0).astype(int), np.nan)
    return f.replace([np.inf, -np.inf], np.nan)


def _validate_option_times(d, cutoff):
    """A date-only export is retrospective. Timed rows must prove availability."""
    fields = ["observed", "published", "retrieved", "available"]
    if cutoff is None and not set(fields).intersection(d):
        return
    if not set(fields).issubset(d):
        raise ValueError("Require observed, published, retrieved and available option timestamps")

    def instant(value):
        value = pd.Timestamp(value)
        if pd.isna(value) or value.tzinfo is None:
            raise ValueError("Option timestamps require timezones")
        return value.tz_convert("UTC")

    for field in fields:
        d[field] = pd.to_datetime(d[field].map(instant), utc=True)
    session = d.observed.dt.tz_convert("America/New_York").dt.tz_localize(None).dt.normalize()
    if not (session.eq(d.date) & d.observed.le(d.published) &
            d.published.le(d.retrieved) & d.retrieved.le(d.available)).all():
        raise ValueError("Option timestamp or session mismatch")
    # This pipeline pairs a day-end book with the closing underlying print.
    # Mid-session snapshots need a separate timestamp-matched spot.
    if not d.empty:
        import pandas_market_calendars as mcal
        schedule = mcal.get_calendar("NYSE").schedule(d.date.min(), d.date.max())
        if not d.observed.eq(d.date.map(schedule.market_close)).all():
            raise ValueError("Expected an exchange-close option observation")
    if cutoff is not None and d.available.gt(instant(cutoff)).any():
        raise ValueError("Options unavailable at cutoff")


def normalized_chain(path, p, *, cutoff=None):
    """Standard, as-traded strikes at all tenors. Never infer adjusted deliverables."""
    d = pd.read_csv(path)
    d.columns = d.columns.str.strip().str.lower()
    req = {"date", "expiration", "strike", "type", "bid", "ask", "volume", "iv", "delta"}
    if not req.issubset(d):
        raise ValueError(f"Chain missing: {sorted(req - set(d))}")
    for col in ["date", "expiration"]:
        dates = pd.to_datetime(d[col], errors="raise")
        if dates.isna().any() or dates.dt.tz is not None or not dates.equals(dates.dt.normalize()):
            raise ValueError("Expected exchange dates for options, not quote timestamps")
        d[col] = dates
    _validate_option_times(d, cutoff)
    d["type"] = d.type.astype(str).str.strip().str.lower().replace({"c":"call", "p":"put"})
    for col in ["strike", "bid", "ask", "volume", "iv", "delta", "gamma", "transaction_count", "open_interest"]:
        if col not in d:
            continue
        d[col] = pd.to_numeric(d[col], errors="coerce")
    d = d.replace([np.inf, -np.inf], np.nan)
    if d.duplicated(["date","expiration","strike","type"]).any():
        raise ValueError("Duplicate option series for a session; supply one consistent snapshot.")
    d["dte"] = (d.expiration - d.date).dt.days
    if "unadjusted_close" not in p and (
        "adjusted_close" in p or "adj_close" in p or
        ("price_basis" in p and not p.price_basis.isin(["raw", "unadjusted", "as_traded"]).all())
    ):
        raise ValueError("Adjusted prices require unadjusted_close for options")
    raw = pd.to_numeric(p.get("unadjusted_close", p.close), errors="raise")
    if not (np.isfinite(raw) & raw.gt(0)).all():
        raise ValueError("Invalid unadjusted spot")
    d["spot"] = d.date.map(raw)
    if "underlying_close" in d:
        matched = d.spot.notna()
        reported = pd.to_numeric(d.loc[matched,"underlying_close"], errors="raise")
        if not np.allclose(reported, d.loc[matched,"spot"], rtol=0, atol=1e-8):
            raise ValueError("Chain underlying_close disagrees with as-traded spot")
    for field in ["adjusted", "is_adjusted", "non_standard"]:
        if field in d and not d[field].astype(str).str.lower().isin(["false", "0"]).all():
            raise ValueError("Unsupported adjusted option contract")
    for field in ["multiplier", "contract_multiplier", "shares_per_contract"]:
        if field in d and not pd.to_numeric(d[field], errors="raise").eq(100).all():
            raise ValueError("Unsupported contract multiplier")
    if "strike_basis" in d and not d.strike_basis.isin(["raw", "unadjusted", "as_traded"]).all():
        raise ValueError("Unsupported strike basis")
    if "ticker" in d:
        occ = d.ticker.astype(str).str.extract(r"^(?:O:)?SPY *(\d{6})([CP])(\d{8})$")
        if not (occ[0].eq(d.expiration.dt.strftime("%y%m%d")) &
                occ[1].eq(d.type.map({"put": "P", "call": "C"})) &
                np.isclose(pd.to_numeric(occ[2]) / 1000, d.strike, rtol=0, atol=1e-9)).all():
            raise ValueError("SPY option ticker disagrees with expiry, side or strike")
    d["mid"] = (d.bid + d.ask) / 2
    d["rel_spread"] = (d.ask - d.bid) / d.mid
    d = d[(d.type.isin(["call","put"])) & d.spot.notna() &
          d.dte.ge(0) & (d.strike > 0) & (d.bid > 0) &
          (d.ask >= d.bid) & (d.rel_spread <= .5) &
          d.iv.between(.001, 5) & d.delta.between(-1, 1) & (d.volume >= 0) &
          (((d.type == "call") & (d.delta >= 0)) |
           ((d.type == "put") & (d.delta <= 0)))].copy()
    for col in ["gamma", "transaction_count", "open_interest"]:
        if col in d:
            # Invalid optional measures are missing, not zero activity.
            d[col] = d[col].where(d[col] >= 0)
    d["moneyness_gap"] = (d.strike / d.spot - 1).abs()

    return d


def eligible_chain(path, p):
    """Keep the original 7–90 DTE study universe after shared validation."""
    d = normalized_chain(path, p)
    return d.loc[d.dte.between(7, 90)].copy()


def chain_features(path, p, *, eligible=None):
    d = eligible_chain(path, p) if eligible is None else eligible

    def near_exp(g, target, low, high):
        s = g[g.dte.between(low, high)]
        if s.empty:
            return s
        days = sorted(s.dte.unique(), key=lambda x: (abs(x-target), x))[0]
        return s[s.dte == days]

    def atm(g):
        if g.empty or g.type.nunique() != 2:
            return np.nan
        vals = [g[g.type == t].sort_values(["moneyness_gap", "strike"]).iloc[0].iv for t in ["call","put"]]
        return float(np.mean(vals))

    def skew(g):
        if g.empty or g.type.nunique() != 2:
            return np.nan
        call, put = g[g.type == "call"], g[g.type == "put"]
        ci = (call.delta - .25).abs().idxmin()
        pi = (put.delta + .25).abs().idxmin()
        if abs(call.loc[ci,"delta"]-.25)>.15 or abs(put.loc[pi,"delta"]+.25)>.15:
            return np.nan
        return float(put.loc[pi,"iv"] - call.loc[ci,"iv"])

    rows = []
    for date,g in d.groupby("date", sort=True):
        volume_band = g[g.dte.between(20,60)]
        vols = volume_band.groupby("type").volume.sum()
        ratio = np.log((vols.get("put",0)+1)/(vols.get("call",0)+1)) if len(vols)==2 else np.nan
        g30 = near_exp(g, 30, 20, 45)
        rows.append({"date":date, "log_put_call_volume":ratio, "atm_iv_30":atm(g30),
                     "put_call_skew_25d":skew(g30),
                     "iv_term_10_60":atm(near_exp(g,10,7,21))-atm(near_exp(g,60,45,90)),
                     "median_rel_spread":volume_band.rel_spread.median()})
    if not rows:
        raise ValueError("No usable options observations after validation/liquidity filters.")
    a = pd.DataFrame(rows).set_index("date").reindex(p.index)
    a["iv_change_5"] = a.atm_iv_30.diff(5)  # five underlying sessions
    return a[CHAIN]


def vix_features(path, p):
    d = pd.read_csv(path)
    d.columns = d.columns.str.strip().str.lower()
    date_col = "observation_date" if "observation_date" in d else "date"
    val_col = "vixcls" if "vixcls" in d else "vix"
    d[date_col] = pd.to_datetime(d[date_col], errors="raise").dt.normalize()
    d = d.set_index(date_col).sort_index()
    if not d.index.is_unique:
        raise ValueError("Duplicate VIX session")
    s = pd.to_numeric(d[val_col], errors="coerce").reindex(p.index).shift(1)
    # Conservative one-session publication delay; verify actual vendor timestamps.
    return pd.DataFrame({"vix_lag1":s, "vix_change_5_lag1":s.diff(5)}, index=p.index)


def build_features(prices, chain=None, vix=None):
    p = read_prices(prices)
    f = price_features(p)
    opt = []
    if chain:
        f = f.join(chain_features(chain,p))
        opt += CHAIN
    if vix:
        f = f.join(vix_features(vix,p))
        opt += VIX
    if not opt:
        raise ValueError("Supply --chain and/or --vix for the options-information comparison.")
    # Require warm-up and at least one observed options feature; no forward fill.
    f = f.loc[f[PRICE].notna().all(axis=1) & f[opt].notna().any(axis=1)]
    return f, opt


def models():
    return {
        "logistic": make_pipeline(SimpleImputer(strategy="median", keep_empty_features=True),
                                  StandardScaler(), LogisticRegression(C=.1, max_iter=1000, random_state=SEED)),
        "random_forest": make_pipeline(SimpleImputer(strategy="median", keep_empty_features=True),
                                       RandomForestClassifier(n_estimators=120, max_depth=5, min_samples_leaf=15,
                                                              random_state=SEED, n_jobs=1)),
        "gradient_boosting": make_pipeline(SimpleImputer(strategy="median", keep_empty_features=True),
                                          HistGradientBoostingClassifier(max_iter=100, max_leaf_nodes=9,
                                                                        learning_rate=.05, l2_regularization=2,
                                                                        random_state=SEED)),
    }


def probability(model, x):
    classes = list(model.classes_)
    if 1 not in classes:
        return np.zeros(len(x))
    return model.predict_proba(x)[:, classes.index(1)]


def fit_one(model, frame, cols):
    return clone(model).fit(frame[cols], frame.target.astype(int))


def score(y, prob):
    prob = np.clip(prob, 1e-6, 1-1e-6)
    pred = (prob >= .5).astype(int)
    return {"accuracy":float(accuracy_score(y,pred)),
            "balanced_accuracy": float(balanced_accuracy_score(y,pred)),
            "roc_auc":float(roc_auc_score(y,prob)) if len(np.unique(y))==2 else None,
            "brier":float(brier_score_loss(y,prob)),
            "log_loss":float(log_loss(y,prob,labels=[0,1]))}


def paired_log_loss_interval(y, price_prob, options_prob, block=21, draws=2000):
    """Paired moving-block bootstrap; descriptive uncertainty, not a trading test."""
    y = np.asarray(y, dtype=float)
    def losses(prob):
        prob = np.clip(np.asarray(prob), 1e-6, 1-1e-6)
        return -(y*np.log(prob) + (1-y)*np.log1p(-prob))
    delta = losses(options_prob) - losses(price_prob)
    n = len(delta)
    if n < block or block < 1 or draws < 1:
        raise ValueError("Require positive draws and 1 <= block <= sample size")
    rng = np.random.default_rng(SEED)
    means = []
    for _ in range(draws):
        starts = rng.integers(0, n-block+1, size=int(np.ceil(n/block)))
        indices = (starts[:, None] + np.arange(block)).ravel()[:n]
        means.append(delta[indices].mean())
    return {"mean": float(delta.mean()),
            "ci95": np.quantile(means, [.025, .975]).tolist(),
            "block_observations": block, "draws": draws,
            "note": "Descriptive moving-block interval; no correction for repeated research."}


def input_audit(prices, chain, vix, features, opt):
    sources = {}
    for name, path in [("prices", prices), ("chain", chain), ("vix", vix)]:
        if path:
            sources[name] = {"path": str(path),
                             "sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest()}
    return {"sources": sources, "usable_feature_rows": len(features),
            "missing_fraction": {c: float(features[c].isna().mean()) for c in opt},
            "provenance_status": "Vendor timing and session completeness require external validation"}


def select_model(dev, cols):
    # Selection exclusively on pre-holdout expanding validation folds.
    splitter = TimeSeriesSplit(n_splits=4, gap=1)
    results = {}
    candidates = models()
    for name, model in candidates.items():
        losses = []
        for tr, va in splitter.split(dev):
            train, val = dev.iloc[tr], dev.iloc[va]
            assert train.target_date.iloc[-1] < val.index[0]
            if train.target.nunique() < 2:
                raise ValueError("A training fold has only one class.")
            fitted = fit_one(model, train, cols)
            losses.append(score(val.target, probability(fitted,val[cols]))["log_loss"])
        results[name] = float(np.mean(losses))
    winner = min(results, key=results.get)
    return winner, candidates[winner], results


def holdout_predict(frame, start, model, cols, block):
    output = []
    for t in range(start, len(frame), block):
        # Purge one observation. All training labels must be known strictly
        # before the first feature date in the next testing block.
        test = frame.iloc[t:t+block]
        train = frame.iloc[:t-1]
        assert train.target_date.iloc[-1] < test.index[0]
        fitted = fit_one(model,train,cols)
        output.extend(probability(fitted,test[cols]))
    return np.asarray(output)


def proxy_returns(p, actual_returns, cost_bps):
    # Flat overnight, enters next session open, exits close. Underlying proxy ONLY.
    pos = np.where(p>=.55, 1, np.where(p<=.45, -1, 0))
    net = pos*actual_returns - np.abs(pos)*2*cost_bps/10000
    return pos, net


def backtest_stats(net, pos):
    equity = np.r_[1., np.cumprod(1+net)]
    dd = equity / np.maximum.accumulate(equity) - 1
    sd = np.std(net, ddof=1)
    return {"cumulative_return":float(equity[-1]-1),
            "max_drawdown":float(dd.min()),
            "annualized_sharpe_zero_rf":float(np.sqrt(252)*np.mean(net)/sd) if sd>0 else None,
            "trade_days":int(np.count_nonzero(pos)), "test_days":len(net)}


def run(prices, chain, vix, out, dataset, block=21, cost_bps=2):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    all_f, opt = build_features(prices,chain,vix)
    f = all_f.dropna(subset=META).copy()
    if len(f)<250:
        raise ValueError("At least 250 usable labeled sessions required; 1,000+ preferred.")
    start = int(len(f)*.8)
    dev = f.iloc[:start-1]  # purged boundary
    test = f.iloc[start:]
    if dev.target.nunique()<2 or test.target.nunique()<2:
        raise ValueError("Both development and holdout need both outcome classes.")
    preds = pd.DataFrame({"target_date":test.target_date,"target":test.target.astype(int),
                          "next_return":test.next_return},index=test.index)
    metrics = {"dataset":dataset,"target":"next_session_open_to_close_up",
               "input_audit":input_audit(prices, chain, vix, all_f, opt),
               "rows":len(f),"development_rows":len(dev),"holdout_rows":len(test),
               "holdout_start":str(test.index[0].date()),"holdout_end":str(test.index[-1].date()),
               "refit_every_sessions":block,"one_way_cost_bps":cost_bps, "models":{}}
    dummy = DummyClassifier(strategy="prior")
    preds["base_rate"] = holdout_predict(f,start,dummy,PRICE,block)
    metrics["models"]["base_rate"] = score(test.target,preds.base_rate)
    winners = {}
    for name, cols in [("price_only",PRICE),("price_plus_options",PRICE+opt)]:
        choice,model,cv = select_model(dev,cols)
        p = holdout_predict(f,start,model,cols,block)
        preds[name] = p
        metrics["models"][name] = {"chosen_model":choice,"dev_cv_log_loss":cv,**score(test.target,p)}
        pos,net = proxy_returns(p,test.next_return.to_numpy(),cost_bps)
        preds[name+"_position"],preds[name+"_proxy_return"] = pos,net
        metrics["models"][name]["underlying_proxy"] = backtest_stats(net,pos)
        winners[name] = (model,cols,choice)
    metrics["options_delta_log_loss"] = (metrics["models"]["price_plus_options"]["log_loss"]-
                                          metrics["models"]["price_only"]["log_loss"])
    metrics["options_log_loss_uncertainty"] = paired_log_loss_interval(
        test.target, preds.price_only, preds.price_plus_options)
    # Fit final research artifact on all known labels, predicting the latest
    # complete session only if an unlabeled feature row exists.
    model,cols,choice = winners["price_plus_options"]
    fitted = fit_one(model,f,cols)
    dump({"model":fitted,"features":cols,"dataset":dataset,"model_name":choice},out/"model.joblib")
    latest = all_f.iloc[[-1]]
    if pd.isna(latest.target.iloc[0]):
        metrics["latest_research_forecast"]={"feature_date":str(latest.index[0].date()),
                                             "probability_up":float(probability(fitted,latest[cols])[0]),
                                             "note":"Next session direction; not option return or advice."}
    preds.index.name="feature_date"
    preds.to_csv(out/"holdout_predictions.csv")
    (out/"metrics.json").write_text(json.dumps(metrics,indent=2,allow_nan=False)+"\n")
    fig,axes=plt.subplots(2,1,figsize=(10,7),layout="constrained")
    names=["base_rate","price_only","price_plus_options"]
    axes[0].bar(["Prior","Price only","Price + options"],
                [metrics["models"][n]["log_loss"] for n in names],color=["#7c8799","#45628c","#178777"])
    axes[0].set_ylabel("Holdout log loss (lower is better)")
    axes[0].set_title(f"{dataset.upper()} — walk-forward evaluation")
    for n in names[1:]:
        equity=(1+preds[n+"_proxy_return"]).cumprod()
        axes[1].plot(preds.target_date,equity,label=n.replace("_"," "))
    axes[1].set_ylabel("Underlying proxy equity (start = 1)")
    axes[1].set_xlabel("Target session")
    axes[1].legend()
    fig.savefig(out/"evaluation.png",dpi=160)
    plt.close(fig)
    print(json.dumps(metrics,indent=2,allow_nan=False))
    return metrics


def demo_data(out, n=1250):
    """Fictional data only; weekdays are not actual exchange sessions."""
    out=Path(out); out.mkdir(parents=True,exist_ok=True)
    r=np.random.default_rng(SEED)
    dates=pd.bdate_range("2018-01-01",periods=n)
    sentiment=r.normal(0,1,n)
    # Deliberately planted relationship solely to exercise the model pipeline.
    moves=r.normal(.0002,.009,n)+.002*np.r_[0,sentiment[:-1]]
    gaps=r.normal(0,.002,n)
    op=np.empty(n); cl=np.empty(n); op[0]=100
    for i in range(n):
        if i: op[i]=cl[i-1]*(1+gaps[i])
        cl[i]=op[i]*(1+moves[i])
    highs=np.maximum(op,cl)*(1+r.uniform(0,.008,n))
    lows=np.minimum(op,cl)*(1-r.uniform(0,.008,n))
    pd.DataFrame({"date":dates,"open":op,"high":highs,"low":lows,"close":cl,
                  "volume":r.integers(1_000_000,10_000_000,n)}).to_csv(out/"prices.csv",index=False)
    vix=np.clip(20+r.normal(0,2,n)+3*np.abs(sentiment),10,60)
    pd.DataFrame({"date":dates,"vix":vix}).to_csv(out/"vix.csv",index=False)
    rows=[]
    for i,date in enumerate(dates):
        for dte in [10,30,60]:
            for delta_abs,multi in [(.25,.96),(.50,1.),(.75,1.04)]:
                for typ in ["call","put"]:
                    # For calls, larger strike means lower delta; reverse for puts.
                    m=2-multi if typ=="call" else multi
                    k=round(cl[i]*m,3)
                    iv=max(.05, vix[i]/100+(.008 if typ=="put" else -.008)*sentiment[i]+.0004*dte)
                    mid=max(.1,cl[i]*iv*np.sqrt(dte/365)*.15)
                    spread=.04*mid
                    vol=max(1, int(250*np.exp((.20 if typ=="call" else -.20)*sentiment[i])+r.integers(1,80)))
                    rows.append((date,date+pd.Timedelta(days=int(dte)),k,typ,mid-spread/2,mid+spread/2,vol,iv,
                                 delta_abs if typ=="call" else -delta_abs))
    pd.DataFrame(rows,columns=["date","expiration","strike","type","bid","ask","volume","iv","delta"]).to_csv(out/"chain.csv",index=False)
    return out/"prices.csv",out/"chain.csv",out/"vix.csv"


def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="cmd",required=True)
    for cmd in ["demo","train"]:
        q=sub.add_parser(cmd)
        q.add_argument("--out",default="runs/"+cmd)
        q.add_argument("--block",type=int,default=21)
        q.add_argument("--cost-bps",type=float,default=2)
        if cmd=="train":
            q.add_argument("--prices",required=True)
            q.add_argument("--chain")
            q.add_argument("--vix")
    a=p.parse_args()
    if a.block<1 or a.cost_bps<0:
        p.error("--block must be positive and --cost-bps nonnegative")
    if a.cmd=="demo":
        prices,chain,vix=demo_data(Path(a.out)/"synthetic_data")
        run(prices,chain,vix,a.out,"synthetic_demo",a.block,a.cost_bps)
    else:
        run(a.prices,a.chain,a.vix,a.out,"user_supplied_unverified",a.block,a.cost_bps)


if __name__=="__main__":
    main()
