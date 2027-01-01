"""Experimental SPY models. Exchange-close labels, expanding session splits.

Historical inputs assume completed bars at their timestamps. Only a subsequent
writer observing actual receipts may issue prospective forecasts.
"""

import hashlib
import json
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.special import expit
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import roc_auc_score
from .tv_data import calendar, ET

HORIZONS = ("5m", "15m", "30m", "60m", "remaining", "next")
STEP = pd.Timedelta(minutes=5)
STATUS = "EXPERIMENTAL_UNPROMOTED"
VERSION = "forward_core_v1"
FIRST_TEST_SESSION = "2026-12-16"
HOLDOUT = "2026-12-31"


def digest(data):
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def check(frame, features):
    if (
        frame.empty
        or frame.index.tz is None
        or not frame.index.equals(features.index)
        or not frame.index.is_unique
        or not frame.index.is_monotonic_increasing
        or not np.isfinite(frame[["open", "close"]]).all().all()
        or frame[["open", "close"]].min().min() <= 0
    ):
        raise ValueError("Expected aligned increasing completed bars")
    days = frame.index.tz_convert(ET).tz_localize(None).normalize()
    schedule = calendar(
        str(days[0].date()), str((days[-1] + pd.Timedelta(days=14)).date())
    )
    valid = pd.DatetimeIndex(
        [
            x
            for s in schedule.itertuples()
            if s.market_open <= frame.index[-1]
            for x in pd.date_range(
                s.market_open,
                min(s.market_close, frame.index[-1]),
                freq="5min",
                inclusive="right",
            )
        ]
    )
    if not frame.index.equals(valid):
        raise ValueError("Require contiguous regular sessions through feature cutoff")
    return schedule


def boundaries(t, schedule, horizon):
    """Earliest proxy entry and target maturity. Fixed horizons measure from t."""
    if horizon not in HORIZONS:
        raise ValueError("Unknown prediction horizon")
    day = t.tz_convert(ET).tz_localize(None).normalize()
    i = schedule.index.get_loc(day)
    opened, closed = schedule.market_open.iloc[i], schedule.market_close.iloc[i]
    if t < opened + STEP or t >= closed or (t - opened) % STEP:
        return None
    if horizon == "next":
        if t != closed - STEP or i + 1 >= len(schedule):
            return None
        return schedule.market_open.iloc[i + 1], schedule.market_close.iloc[i + 1]
    end = (
        closed
        if horizon == "remaining"
        else t + pd.Timedelta(minutes=int(horizon[:-1]))
    )
    if end > closed:
        return None
    return t + STEP, end


def targets(frame, schedule, horizon):
    """Require an actual endpoint and, for next-session, a regular-session open."""
    close = frame.close.to_dict()
    opening = frame.open.to_dict()
    rows = []
    for t in frame.index:
        span = boundaries(t, schedule, horizon)
        if not span:
            continue
        entry, end = span
        if end not in close:
            continue
        reference = opening[entry + STEP] if horizon == "next" else close[t]
        ret = close[end] / reference - 1
        rows.append(
            dict(
                bar_end=t,
                session=str(t.date()),
                target_end_utc=end,
                entry_utc=entry,
                price=close[t],
                entry_price=reference if horizon == "next" else close[entry],
                exit_price=close[end],
                outcome=int(ret > 0),
                realized_return=ret,
            )
        )
    return pd.DataFrame(rows)


def weights(df):
    return 1 / df.groupby("session").session.transform("size").to_numpy()


def fit(df, columns, horizon):
    """Equal mass for each session. Fixed penalties and no validation tuning."""
    w = weights(df)
    x = df[columns].to_numpy(float)
    if not np.isfinite(x).all():
        raise ValueError("Nonfinite training data")
    mu = np.average(x, axis=0, weights=w)
    sd = np.sqrt(np.average((x - mu) ** 2, axis=0, weights=w))
    sd[sd < 1e-12] = 1
    z = (x - mu) / sd
    y = df.outcome
    baseline = float((np.dot(w, y) + 1) / (w.sum() + 2))
    if y.nunique() < 2:
        return None
    logit = LogisticRegression(C=0.25, max_iter=2000, tol=1e-9).fit(
        z, y, sample_weight=w
    )
    ridge = Ridge(alpha=10).fit(z, df.realized_return, sample_weight=w)
    cutoff = df.target_end_utc.max().isoformat()
    model = dict(
        spec=VERSION,
        status=STATUS,
        horizon=horizon,
        columns=columns,
        mean=mu.tolist(),
        scale=sd.tolist(),
        coefficients=logit.coef_[0].tolist(),
        intercept=float(logit.intercept_[0]),
        return_coefficients=ridge.coef_.tolist(),
        return_intercept=float(ridge.intercept_),
        training_cutoff_utc=cutoff,
        training_sessions=int(df.session.nunique()),
        training_rows=len(df),
        baseline_probability=baseline,
        baseline_version=digest(["beta11_session", horizon, cutoff, baseline]),
    )
    return dict(model, model_version=digest(model))


def compute(model, rows):
    x = rows[model["columns"]].to_numpy(float)
    z = (x - model["mean"]) / model["scale"]
    if not np.isfinite(z).all():
        raise ValueError("Unavailable features")
    effects = z * model["coefficients"]
    return (
        expit(effects.sum(axis=1) + model["intercept"]),
        z @ model["return_coefficients"] + model["return_intercept"],
        z,
        effects,
    )


def train(frame, features, groups, regimes):
    if str(frame.index[-1].date()) >= HOLDOUT:
        raise ValueError("Prospective sessions are reserved")
    sched = check(frame, features)
    columns = list(dict.fromkeys(c for names in groups.values() for c in names))
    if not columns or not regimes.index.equals(frame.index):
        raise ValueError("Missing factor or regime data")
    data = features[columns].replace([np.inf, -np.inf], np.nan)
    core = groups["core"]
    results = []
    models = {}
    for h in HORIZONS:
        table = targets(frame, sched, h).join(
            data, on="bar_end", validate="many_to_one"
        )
        ready = table.dropna(subset=core)
        final = fit(ready, core, h)
        if final:
            models[h] = final
        for session, validation in table[table.session >= FIRST_TEST_SESSION].groupby(
            "session"
        ):
            start = pd.Timestamp(session, tz=ET)
            earlier = ready.loc[ready.target_end_utc < start]
            if earlier.empty:
                continue
            model = fit(earlier, core, h)
            if not model:
                continue
            v = validation.dropna(subset=core).copy()
            if v.empty:
                continue
            v["horizon"] = h
            v["eligible_slots"] = len(validation)
            v["probability_up"], v["expected_return"], _, _ = compute(model, v)
            for k in (
                "model_version",
                "training_cutoff_utc",
                "baseline_probability",
                "baseline_version",
                "status",
            ):
                v[k] = model[k]
            v["regime"] = (
                regimes.reindex(v.bar_end)
                .agg(lambda r: " · ".join(r.dropna()), axis=1)
                .to_numpy()
            )
            v["trend_regime"] = regimes.reindex(v.bar_end)["trend"].to_numpy()
            v["volatility_regime"] = regimes.reindex(v.bar_end)["volatility"].to_numpy()
            # Train historical half-hour and momentum frequencies on identical earlier rows.
            for name, by in (
                (
                    "clock",
                    lambda d: (
                        d.bar_end.dt.tz_convert(ET).dt.hour * 2
                        + d.bar_end.dt.minute // 30
                    ),
                ),
                ("momentum", lambda d: (d.ret_1 > 0).astype(int)),
            ):
                bucket = earlier.groupby(by(earlier)).outcome.agg(["sum", "size"])
                probability = (bucket["sum"] + 1) / (bucket["size"] + 2)
                v[name + "_probability"] = (
                    by(v).map(probability).fillna(model["baseline_probability"])
                )
            for group, names in groups.items():
                if group == "core" or not names:
                    continue
                expanded = list(dict.fromkeys(core + names))
                subset = earlier.dropna(subset=expanded)
                valid = v.dropna(subset=expanded)
                if valid.empty or subset.empty:
                    continue
                ref = fit(subset, core, h)
                alt = fit(subset, expanded, h)
                if ref and alt:
                    v.loc[valid.index, "ref_" + group] = compute(ref, valid)[0]
                    v.loc[valid.index, "plus_" + group] = compute(alt, valid)[0]
            results.append(v)
    return models, pd.concat(results, ignore_index=True)


def point_loss(y, p):
    """Unclipped Bernoulli loss. Infinite penalties remain visible."""
    with np.errstate(divide="ignore"):
        return -np.log(np.where(y == 1, p, 1 - p))


def interval(values, block):
    a = np.asarray(values)
    if len(a) < 2 * block:
        return None, None
    rng = np.random.default_rng(42)
    starts = rng.integers(len(a), size=(10000, int(np.ceil(len(a) / block))))
    indices = (starts[:, :, None] + np.arange(block)).reshape(10000, -1)[
        :, : len(a)
    ] % len(a)
    return tuple(np.quantile(a[indices].mean(axis=1), [0.025, 0.975]))


def metrics(d, score="probability_up", simulate=False):
    y = d.outcome.to_numpy()
    p = d[score].to_numpy()
    w = weights(d)

    def avg(a):
        return float(np.average(a, weights=w))

    correct = (p >= 0.5) == y
    prior = d.baseline_probability.to_numpy()
    delta = point_loss(y, p) - point_loss(y, prior)
    block = 21 if d.horizon.iloc[0] == "next" else 5
    lo, hi = interval(pd.Series(delta, index=d.session).groupby(level=0).mean(), block)
    both = len(np.unique(y)) == 2
    vals = dict(
        sessions=d.session.nunique(),
        predictions=len(d),
        accuracy=avg(correct),
        balanced_accuracy=np.mean(
            [np.average(correct[y == k], weights=w[y == k]) for k in (0, 1)]
        )
        if both
        else None,
        baseline_accuracy=avg((prior >= 0.5) == y),
        log_loss=avg(point_loss(y, p)),
        baseline_log_loss=avg(point_loss(y, prior)),
        clock_log_loss=avg(point_loss(y, d.clock_probability)),
        momentum_log_loss=avg(point_loss(y, d.momentum_probability)),
        random_walk_log_loss=float(np.log(2)),
        brier=avg((p - y) ** 2),
        roc_auc=roc_auc_score(y, p, sample_weight=w) if both else None,
        loss_difference=avg(delta),
        loss_low=lo,
        loss_high=hi,
    )
    if simulate:
        # Single share, non-overlapping, precommitted hold to maturity. Fixed $0.02 per side.
        eligible = d.loc[d.entry_utc < d.target_end_utc]
        balance = peak = 10000.0
        drawdown = 0.0
        count = 0
        until = None
        for r in eligible.sort_values("bar_end").itertuples():
            if (
                (until is not None and r.bar_end < until)
                or r.probability_up < 0.5
                or r.expected_return * r.price <= 0.04
                or r.entry_price + 0.02 > balance
            ):
                continue
            balance += r.exit_price - r.entry_price - 0.04
            peak = max(peak, balance)
            drawdown = max(drawdown, 1 - balance / peak)
            until = r.target_end_utc
            count += 1
        vals.update(
            coverage=len(d) / d.groupby("session").eligible_slots.first().sum(),
            simulated_trades=count,
            simulated_return=balance / 10000 - 1 if len(eligible) else None,
            max_drawdown=drawdown if len(eligible) else None,
        )
    return vals


def summaries(oos):
    scores = []
    ablations = []
    regimes = []
    for h, d in oos.groupby("horizon", sort=False):
        scores.append(dict(horizon=h, **metrics(d, simulate=True)))
        for col in ["trend_regime", "volatility_regime"]:
            for label, part in d.groupby(col):
                regimes.append(dict(horizon=h, regime=label, **metrics(part)))
        for col in d.filter(regex="^plus_"):
            group = col.removeprefix("plus_")
            ref = "ref_" + group
            part = d.dropna(subset=[col, ref])
            if part.empty:
                continue
            loss = lambda c: np.average(
                point_loss(part.outcome, part[c]), weights=weights(part)
            )
            ablations.append(
                dict(
                    horizon=h,
                    group=group,
                    sessions=part.session.nunique(),
                    predictions=len(part),
                    core_loss=loss(ref),
                    expanded_loss=loss(col),
                    difference=loss(col) - loss(ref),
                )
            )
    return tuple(map(pd.DataFrame, (scores, ablations, regimes)))


def predict(frame, features, artifact_dir):
    """Score only the latest completed bar, never historical reconstructions."""
    from .forward_features import regime
    from .providers.base_provider import now, stamp

    if frame.empty:
        return []
    t = frame.index[-1]
    artifact = json.loads((Path(artifact_dir) / "models.json").read_text())
    frozen = stamp(artifact["frozen_at_utc"])
    clock = now()
    if t <= frozen or t > clock or clock >= t + STEP or str(t.date()) < HOLDOUT:
        return []
    sched = check(frame, features)
    if (
        "available" not in frame
        or frame.available.isna().any()
        or frame.available.max() > clock
        or (frame.available < frame.index).any()
    ):
        return []
    rows = []
    context = regime(features)
    technical = {k: float(v) for k, v in features.iloc[-1].items() if np.isfinite(v)}
    for h, model in artifact["models"].items():
        span = boundaries(t, sched, h)
        if not span:
            continue
        if (
            model["horizon"] != h
            or model["spec"] != VERSION
            or model["status"] != STATUS
            or digest({k: v for k, v in model.items() if k != "model_version"})
            != model["model_version"]
            or stamp(model["training_cutoff_utc"]) >= frozen
        ):
            raise ValueError("Candidate identity mismatch")
        p, expected, z, impacts = compute(model, features.tail(1))
        cols = model["columns"]
        rows.append(
            dict(
                horizon=h,
                bar_end=t.isoformat(),
                session=str(t.date()),
                entry_utc=span[0].isoformat(),
                target_end_utc=span[1].isoformat(),
                price=float(frame.close.iloc[-1]),
                probability_up=float(p[0]),
                expected_return=float(expected[0]),
                feature_values={k: technical[k] for k in cols},
                standardized_inputs=dict(zip(cols, map(float, z[0]))),
                coefficients=dict(zip(cols, model["coefficients"])),
                intercept=model["intercept"],
                contributions_log_odds=dict(zip(cols, map(float, impacts[0]))),
                technical=technical,
                regimes=context,
                regime=" · ".join(context),
                model_version=model["model_version"],
                baseline_probability=model["baseline_probability"],
                baseline_version=model["baseline_version"],
                training_cutoff_utc=model["training_cutoff_utc"],
                frozen_at_utc=frozen.isoformat(),
                status=STATUS,
            )
        )
    return rows
