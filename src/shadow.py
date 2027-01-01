"""Explicitly frozen candidate. No connection to broker execution or baseline selection."""

import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pandas_market_calendars as mcal
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from direction_model import PRICE

from .experiments import digest, register
from .feature_engineering import build
from .inference import inference_frame
from .live import atomic_json, make_forecast, next_session
from .market_regimes import regimes
from .nexus_live import LiveDataError
from .providers.base_provider import Unavailable, now, stamp
from .research_forecast import DATA, ROOT, prices, publish

FEATURES = PRICE + ["technical_rsi_14", "pattern_range_breakout", "pattern_bull_flag"]
CONFIG = dict(exchange_calendar="NYSE", target="open_to_close", pattern_lookback=40)
REGISTRY = ROOT / "runs" / "shadow"


def prior_probability():
    from .research_forecast import daily_benchmark

    return daily_benchmark().bundle["probability_model"]["constant"]


def freeze(source, registry=REGISTRY):
    """Fit once on complete labels. No historical scores used for selection."""
    source = Path(source)
    before = digest(source)
    frame, _, _ = build(source, config=CONFIG)
    train = frame.dropna(subset=FEATURES + ["target"])
    if len(train) < 252 or train.target.nunique() != 2:
        raise ValueError(
            "Require at least 252 eligible training sessions and both labels"
        )
    model = make_pipeline(
        StandardScaler(), LogisticRegression(random_state=42, max_iter=1000)
    )
    model.fit(train[FEATURES], train.target.astype(int))
    frozen = now()
    spec = dict(
        selected_arm="logistic_price_rsi_breakout_flag_v1",
        frozen_at_utc=frozen.isoformat(),
        training_label_end=str(train.target_date.max().date()),
    )
    bundle = dict(
        config=CONFIG,
        specification=spec,
        probability_model=dict(features=FEATURES, estimator=model, sigmoid=None),
    )
    if digest(source) != before:
        raise ValueError("Source changed during training")
    import tempfile

    with tempfile.TemporaryDirectory() as work:
        artifact = Path(work) / "candidate.joblib"
        joblib.dump(bundle, artifact)
        directory = register(
            registry,
            {"prices": source},
            artifact,
            state="EXPERIMENTAL",
            model_version=spec["selected_arm"],
            training=[str(train.index.min().date()), spec["training_label_end"]],
            seed=42,
            validation=None,
            test=None,
            metrics=None,
            features=FEATURES,
            configuration=CONFIG,
            prior_counts=dict(up=int(train.target.sum()), total=len(train)),
            hyperparameters=model[-1].get_params(),
            feature_cutoff=str(train.index[-1].date()),
            hypothesis="Price, RSI and confirmed breakouts and flags improve next-session log loss over the prior.",
            conclusion="Unscored. Requires future matched observations.",
        )
        (directory / artifact.name).write_bytes(artifact.read_bytes())
    return directory.name


def verified_artifact(run_id, registry=REGISTRY):
    if len(run_id) != 32 or any(c not in "0123456789abcdef" for c in run_id):
        raise ValueError("Invalid experiment ID")
    directory = registry / run_id
    meta = json.loads((directory / "experiment.json").read_text())
    artifact = directory / "candidate.joblib"
    if meta["experiment_id"] != run_id or digest(artifact) != meta["artifact_sha256"]:
        raise ValueError("Candidate artifact mismatch")
    for filename, checksum in meta["source_checksums"].items():
        if (
            filename
            in {
                "src/feature_engineering.py",
                "src/chart_patterns.py",
                "src/technical_indicators.py",
                "direction_model.py",
                "src/inference.py",
            }
            and digest(ROOT / filename) != checksum
        ):
            raise ValueError(
                "Feature code changed. Review before freezing a new version."
            )
    return artifact, meta


def load_version(run_id, registry=REGISTRY):
    artifact, meta = verified_artifact(run_id, registry)
    return joblib.load(artifact), meta


def select(run_id, registry=REGISTRY):
    load_version(run_id, registry)
    record = dict(experiment_id=run_id, state="SHADOW", selected_at=now().isoformat())
    publish(registry / "history" / (str(now().value) + ".json"), record)
    publish(registry / run_id / "registration.json", record)
    atomic_json(registry / "selected.json", record)


def daily(report, root=DATA, registry=REGISTRY):
    selected = json.loads((registry / "selected.json").read_text())
    version = selected["experiment_id"]
    bundle, meta = load_version(version, registry)
    cutoff = now()
    rows = [
        x
        for x in report["rows"]
        if x["provider"] == "nexustrade"
        and x["kind"] == "equity"
        and x["symbol"] == "SPY"
        and x["precision"] == "session"
    ]
    from .tv_telemetry import stage

    with stage(2, "Daily validation and normalization", len(rows)):
        p = prices(rows, cutoff)
    target, opened, _ = next_session(p.index[-1], cutoff)
    path = root / "shadow" / version / (str(target.date()) + ".json")
    if path.exists():
        return json.loads(path.read_text())
    with stage(4, "Daily feature matrix including patterns", len(p)):
        feature = inference_frame(p, bundle, cutoff).tail(1)
    pipeline = bundle["probability_model"]["estimator"]
    effects = pipeline[0].transform(feature)[0] * pipeline[1].coef_[0]
    issued = now()
    if issued >= opened or stamp(selected["selected_at"]) > cutoff:
        raise Unavailable("Pre-open window closed or selection not yet valid")
    with stage(9, "Frozen daily logistic", 1):
        forecast = make_forecast(p, bundle, meta["artifact_sha256"], issued, None)
    if now() >= opened:
        raise LiveDataError("Forecast completed after open")
    with stage(8, "Daily price regimes", len(p)):
        reg = regimes(p).iloc[-1]
    # Extend the frozen training counts only with labels available by issuance.
    later = p.loc[p.index > pd.Timestamp(bundle["specification"]["training_label_end"])]
    counts = meta.get("prior_counts")
    expanding = None
    if counts and not later.empty:
        sessions = (
            mcal.get_calendar("NYSE")
            .schedule(bundle["specification"]["training_label_end"], p.index[-1])
            .index[1:]
        )
        if later.index.equals(sessions):
            expanding = float(
                (counts["up"] + int((later.close > later.open).sum()))
                / (counts["total"] + len(later))
            )
    forecast.update(
        expanding_probability=expanding,
        standardized_inputs=dict(
            zip(FEATURES, map(float, pipeline[0].transform(feature)[0]))
        ),
        forecast_id=version + "-" + forecast["target_date"],
        experiment_id=version,
        feature_version=meta["source_checksums"]["src/feature_engineering.py"],
        baseline_probability=prior_probability(),
        cutoff=cutoff.isoformat(),
        provider="nexustrade",
        snapshot=report["snapshot"],
        regimes=reg[reg == 1].index.tolist(),
        contributions_log_odds=dict(zip(FEATURES, map(float, effects))),
        abstained=False,
        data_quality="completed NYSE series",
        status="SHADOW",
        validation="experimental",
    )
    with stage(14, "Daily archive", 1):
        return publish(path, forecast)


def evaluate_shadow(report, root=DATA):
    """Append outcomes only from a matching completed session and source."""
    results = []
    for path in (root / "shadow").glob("*/*.json"):
        pred = json.loads(path.read_text())
        close = stamp(pred["target_close_utc"])
        if (
            not stamp(pred["issued_at_utc"])
            < stamp(pred["target_open_utc"])
            < close
            <= now()
        ):
            continue
        out = root / "shadow_outcomes" / path.parent.name / path.name
        if out.exists():
            results.append(json.loads(out.read_text()))
            continue
        rows = [
            r
            for r in report["rows"]
            if r["symbol"] == "SPY"
            and r["provider"] == pred["provider"]
            and r["kind"] == "equity"
            and r["precision"] == "session"
            and stamp(r["observed"]) == close
        ]
        if len(rows) != 1:
            continue
        from .providers.base_provider import fresh

        r = rows[0]
        if (
            r["session"] != "regular"
            or r["basis"] != "split adjusted"
            or not fresh(r, now())
        ):
            continue
        o, c = map(float, (r["values"]["open"], r["values"]["close"]))
        if not all(np.isfinite(x) and x > 0 for x in (o, c)):
            continue
        actual = int(c > o)

        def loss(p):
            return float(-np.log(p if actual else 1 - p))

        results.append(
            publish(
                out,
                dict(
                    forecast_id=pred["forecast_id"],
                    actual=actual,
                    eligible=pred["prospective_eligible"],
                    log_loss=loss(pred["probability_up"]),
                    prior_loss=loss(pred["baseline_probability"]),
                    expanding_loss=loss(pred["expanding_probability"])
                    if pred.get("expanding_probability") is not None
                    else None,
                    observed_at=r["observed"],
                    available=r["available"],
                ),
            )
        )
    return results
