"""Matched exploratory replay. No artifact from this run is selected for live use."""

import argparse
import json
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier
from scipy.special import expit, logit
from sklearn.ensemble import RandomForestClassifier, HistGradientBoostingClassifier
from sklearn.model_selection import TimeSeriesSplit
from threadpoolctl import threadpool_limits
from xgboost import XGBClassifier

from direction_model import PRICE
from .correlation_study import bootstrap_means, holm, interval, screen
from .evaluate import evaluate
from .experiments import register, manifest
from .feature_engineering import build
from .optimize import estimator, fit_sigmoid, settings

SEED = 42
GRID = (0.001, 0.01, 0.1)
PARAMS = dict(random_state=SEED, n_jobs=1, n_estimators=64, max_depth=2)
TARGETS = ("open_to_close", "close_to_close")


def features(frame):
    def starts(prefix):
        return list(frame.filter(regex=f"^{prefix}_"))

    groups = {
        name: PRICE + starts(prefix)
        for name, prefix in [
            ("C_technical", "technical"),
            ("D_patterns", "pattern"),
            ("E_options", "options"),
            ("F_cross", "context"),
        ]
    }
    groups["B_price"] = PRICE
    groups["G_combined"] = list(
        dict.fromkeys(col for cols in groups.values() for col in cols)
    )
    groups["H_regime"] = groups["G_combined"] + starts("regime")
    return groups


def losses(y, p):
    p = np.clip(np.asarray(p), 1e-6, 1 - 1e-6)
    return -np.where(np.asarray(y) == 1, np.log(p), np.log1p(-p))


def logistic(c):
    return estimator(dict(family="logistic", value=c), settings({}), SEED)


def nested(training, test, cols):
    """Only earlier, purged folds drive tuning and sigmoid calibration."""
    scores = {c: [] for c in GRID}
    actual = []
    for old, new in TimeSeriesSplit(n_splits=3, test_size=63, gap=1).split(training):
        a, b = training.iloc[old], training.iloc[new]
        if a.target_date.max() >= b.index.min():
            raise ValueError("Inner labels overlap")
        actual.extend(b.target)
        for c in GRID:
            fit = logistic(c).fit(a[cols], a.target.astype(int))
            scores[c].extend(fit.predict_proba(b[cols])[:, 1])
    chosen = min(GRID, key=lambda c: losses(actual, scores[c]).mean())
    sigmoid = fit_sigmoid(np.asarray(scores[chosen]), np.asarray(actual))
    model = logistic(chosen).fit(training[cols], training.target.astype(int))
    raw = model.predict_proba(test[cols])[:, 1]
    calibrated = expit(
        sigmoid["slope"] * logit(np.clip(raw, 1e-6, 1 - 1e-6)) + sigmoid["intercept"]
    )
    return raw, calibrated, abs(model[-1].coef_[0]), dict(C=chosen, **sigmoid)


def trees():
    return {
        "RF": RandomForestClassifier(**PARAMS, min_samples_leaf=40),
        "LightGBM": LGBMClassifier(
            **PARAMS,
            learning_rate=0.025,
            min_child_samples=40,
            verbosity=-1,
            deterministic=True,
            force_col_wise=True,
        ),
        "XGBoost": XGBClassifier(**PARAMS, learning_rate=0.025, min_child_weight=10),
        "HistGB": HistGradientBoostingClassifier(
            max_iter=64,
            max_depth=2,
            learning_rate=0.025,
            min_samples_leaf=40,
            random_state=SEED,
            early_stopping=False,
        ),
    }


def compare(frame, target):
    groups = features(frame)
    frame = frame.dropna(subset=groups["H_regime"] + ["target", "target_date"])
    if (
        not frame.index.is_unique
        or not frame.index.is_monotonic_increasing
        or not (frame.index < frame.target_date).all()
        or len(frame) < 1000
    ):
        raise ValueError("Require 1,000 ordered, complete, forward-labeled sessions")
    recs = []
    audit = []
    importance = []
    for fold, (old, new) in enumerate(
        TimeSeriesSplit(n_splits=5, test_size=126, gap=1).split(frame)
    ):
        train, test = frame.iloc[old], frame.iloc[new]
        if train.target_date.max() >= test.index.min():
            raise ValueError("Overlapping outer labels")
        predictions = {
            "A_prior": np.full(len(test), train.target.mean()),
            "rolling84": np.full(len(test), train.target.tail(84).mean()),
            "always_up": np.ones(len(test)),
            "momentum5": (test.ret_5 > 0).astype(float),
            "previous": (
                test["intraday_ret" if target == "open_to_close" else "ret_1"] > 0
            ).astype(float),
        }
        record = dict(
            target=target,
            fold=fold,
            train_start=train.index[0],
            train_end=train.index[-1],
            last_label=train.target_date.max(),
            test_start=test.index[0],
            test_end=test.index[-1],
            target_end=test.target_date.max(),
            n_train=len(train),
        )
        for name, cols in groups.items():
            raw, cal, weights, params = nested(train, test, cols)
            predictions[name] = raw
            if name == "H_regime":
                predictions["H_calibrated"] = cal
            audit.append(dict(**record, model=name, **params))
            importance.extend(
                dict(target=target, model=name, fold=fold, feature=c, importance=w)
                for c, w in zip(cols, weights)
            )
        cols = groups["H_regime"]
        forest = trees()
        for name, model in forest.items():
            model.fit(train[cols], train.target.astype(int))
            predictions[name] = model.predict_proba(test[cols])[:, 1]
        predictions["ensemble"] = np.mean(
            [predictions[k] for k in [*forest, "H_regime"]], axis=0
        )
        recent = train.tail(252)
        predictions["rolling_price"] = (
            logistic(0.01)
            .fit(recent[PRICE], recent.target.astype(int))
            .predict_proba(test[PRICE])[:, 1]
        )
        for name, p in predictions.items():
            recs.append(
                pd.DataFrame(
                    dict(
                        date=test.index,
                        target_date=test.target_date,
                        target=target,
                        actual=test.target.astype(int),
                        model=name,
                        probability=p,
                        fold=fold,
                        vol=test.regime_high_volatility,
                        trend=np.select(
                            [test.regime_bull_trend == 1, test.regime_bear_trend == 1],
                            ["up", "down"],
                            "sideways",
                        ),
                    )
                )
            )
    return (
        pd.concat(recs, ignore_index=True),
        pd.DataFrame(audit),
        pd.DataFrame(importance),
    )


def summarize(pred):
    rows = []
    calibration = {}
    parts = []
    for target, group in pred.groupby("target"):
        prior = group[group.model == "A_prior"].set_index("date")
        calibration[target] = {}
        for model, part in group.groupby("model"):
            view = part.set_index("date")
            if not view.actual.equals(prior.actual) or not view.target_date.equals(
                prior.target_date
            ):
                raise ValueError("Unmatched evaluation dates")
            measures = evaluate(view.actual, view.probability.to_numpy())
            calibration[target][model] = measures.pop("calibration")
            delta = losses(view.actual, view.probability) - losses(
                prior.actual, prior.probability
            )
            rows.append(
                dict(
                    target=target,
                    model=model,
                    n=len(view),
                    **measures,
                    delta=delta.mean(),
                    **interval(delta.mean(), bootstrap_means(delta)),
                )
            )
            for by in ["fold", "trend", "vol"]:
                for key, slice_ in view.assign(delta=delta).groupby(by):
                    parts.append(
                        dict(
                            target=target,
                            model=model,
                            split=by,
                            group=key,
                            n=len(slice_),
                            delta=slice_.delta.mean(),
                        )
                    )
    table = pd.DataFrame(rows)
    family = ~table.model.isin(["A_prior", "always_up", "previous", "momentum5"])
    table.loc[family, "p_holm"] = holm(table.loc[family, "p"])
    return table, calibration, pd.DataFrame(parts)


def run(prices, chain, context, vix, out):
    paths = {p.stem: p for p in sorted(context.glob("*.csv")) if p.stem != "SPY"}
    sources = dict(prices=prices, chain=chain, vix=vix, **paths)
    before = manifest(sources)
    config = dict(
        context=paths,
        exchange_calendar="NYSE",
        option_lag_sessions=1,
        options_feature_columns=[
            "atm_iv_30",
            "put_call_skew_25d",
            "iv_term_10_60",
            "iv_change_5",
            "iv_minus_realized",
            "log_put_call_volume",
        ],
    )
    frame, _, p = build(prices, chain, config=config)
    index = pd.read_csv(vix, index_col="date", parse_dates=True).close
    if not index.index.is_unique or not (np.isfinite(index) & (index > 0)).all():
        raise ValueError("Invalid VIX series")
    with threadpool_limits(limits=1):
        results = []
        for target in TARGETS:
            study = frame.copy()
            if target == "close_to_close":
                change = p.close.pct_change(fill_method=None).shift(-1)
                study["target"] = (change > 0).astype(float).where(change.notna())
            print(
                target,
                study.dropna(subset=features(study)["H_regime"]).shape,
                flush=True,
            )
            results.append(compare(study, target))
        pred, audit, importance = [
            pd.concat(t, ignore_index=True) for t in zip(*results)
        ]
        metrics, calibration, stability = summarize(pred)
        associations, rolling, heatmap = screen(frame, p, index)
    if manifest(sources) != before:
        raise ValueError("Research inputs changed during analysis")
    with tempfile.TemporaryDirectory() as temp:
        file = Path(temp) / "predictions.csv"
        pred.to_csv(file, index=False)
        root = register(
            out,
            sources,
            file,
            state="EXPERIMENTAL",
            model_version="matched-daily-v1",
            seed=SEED,
            features=features(frame),
            targets=TARGETS,
            feature_cutoff="Session close proxy, option inputs delayed by one session",
            training=[str(audit.train_start.min()), str(audit.train_end.max())],
            validation="3 x 63 purged inner folds for each outer fold. See audit.csv.",
            test=[str(pred.target_date.min()), str(pred.target_date.max())],
            hyperparameters=dict(
                logistic_C=GRID,
                trees={
                    key: {
                        k: val
                        for k, val in m.get_params().items()
                        if val is not None
                        and not (isinstance(val, float) and not np.isfinite(val))
                    }
                    for key, m in trees().items()
                },
            ),
            metrics=metrics[["target", "model", "log_loss", "brier", "delta"]].to_dict(
                "records"
            ),
            hypothesis="Technical, options or cross-market features improve daily log loss beyond the prior.",
            conclusion="Exploratory archive only. No eligibility for promotion.",
        )
        (root / file.name).write_bytes(file.read_bytes())
    for name, table in dict(
        metrics=metrics,
        audit=audit,
        importance=importance,
        stability=stability,
        associations=associations,
        rolling=rolling,
        heatmap=heatmap,
    ).items():
        table.to_csv(root / (name + ".csv"), index=name == "heatmap")
    (root / "calibration.json").write_text(
        json.dumps(calibration, allow_nan=False, indent=2)
    )
    print(root)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ["prices", "chain", "context", "vix"]:
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("runs/candidates"))
    run(**vars(parser.parse_args()))
