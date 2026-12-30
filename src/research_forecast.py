"""Prospective records only. A day may have one first issuance and one outcome."""

import hashlib
import io
import json
import os
import tempfile
from pathlib import Path

import pandas as pd
from direction_model import read_prices
from .inference import inference_frame

from .chart_patterns import patterns
from .data_loader import validate_sessions
from .live import LiveDataError, FrozenModel, make_forecast, market_state
from .market_regimes import regimes
from .optimize import predict_bundle
from .providers.base_provider import Unavailable, fresh, now, stamp
from .technical_indicators import indicators

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "market_research"


def publish(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        try:
            f.write(json.dumps(value, allow_nan=False, sort_keys=True).encode())
            f.flush()
            os.fsync(f.fileno())
            try:
                os.link(f.name, path)
            except FileExistsError:
                pass
        finally:
            os.unlink(f.name)
    return json.loads(path.read_text())


def history(root=DATA):
    return [
        json.loads(p.read_text()) for p in sorted((root / "forecasts").glob("*.json"))
    ]


def prices(rows, cutoff):
    if not rows or len({x["provider"] for x in rows}) != 1:
        raise Unavailable("no single-source daily series")
    dates = []
    for x in rows:
        if (
            x["symbol"] != "SPY"
            or x["kind"] != "equity"
            or x["session"] != "regular"
            or x["precision"] != "session"
            or x["basis"] != "split adjusted"
            or not fresh(x, cutoff)
        ):
            raise Unavailable("ineligible daily input")
        dates.append(
            dict(
                x["values"],
                date=str(stamp(x["observed"]).tz_convert("America/New_York").date()),
            )
        )
    p = read_prices(io.StringIO(pd.DataFrame(dates).to_csv(index=False)))
    if len(p) < 100:
        raise Unavailable("insufficient lookback")
    validate_sessions(p, end=market_state(cutoff)["expected_completed"], as_of=cutoff)
    import pandas_market_calendars as mcal

    closes = (
        mcal.get_calendar("NYSE").schedule(p.index.min(), p.index.max()).market_close
    )
    if sorted(stamp(x["observed"]) for x in rows) != list(closes):
        raise Unavailable("daily timestamp mismatch")
    return p


def issue(rows, snapshot, context, root=DATA):
    try:
        cutoff = now()
        p = prices(rows, cutoff)
        service = FrozenModel(ROOT / "runs/spy_optimization_001")
        tech = indicators(p).iloc[-1].dropna().to_dict()
        pat = patterns(p).iloc[-1]
        reg = regimes(p).iloc[-1]
        model = service.bundle["probability_model"]
        effects = {}
        if model.get("estimator") is not None:
            feat = inference_frame(p, service.bundle, cutoff)
            last = feat.tail(1)
            for c in feat:
                effects[c] = float(
                    predict_bundle(model, last)[0]
                    - predict_bundle(model, last.assign(**{c: feat[c].median()}))[0]
                )
        record = make_forecast(p, service.bundle, service.model_sha, now(), None)
        if not record["prospective_eligible"] or now() >= stamp(
            record["target_open_utc"]
        ):
            raise Unavailable("outside prospective window")
        record.update(
            status="research_only",
            provider=rows[0]["provider"],
            snapshot=snapshot,
            cutoff=cutoff.isoformat(),
            indicators=tech,
            patterns=pat[pat == 1].index.tolist(),
            regimes=reg[reg == 1].index.tolist(),
            explanation="Historical frequency only. No feature effects."
            if record["model_is_constant_prior"]
            else "Probability change relative to replacing one feature with its trailing median.",
            sensitivity=effects,
            optional_context=context,
            series_sha256=hashlib.sha256(p.to_csv().encode()).hexdigest(),
        )
        return publish(root / "forecasts" / (record["target_date"] + ".json"), record)
    except (Unavailable, ValueError, LiveDataError, KeyError, OSError, TypeError) as e:
        return dict(status="unavailable_data", reason=str(e)[:250])


def evaluate(rows, root=DATA):
    t = now()
    results = []
    for record in history(root):
        day = record["target_date"]
        path = root / "outcomes" / (day + ".json")
        if (
            not stamp(record["issued_at_utc"])
            < stamp(record["target_open_utc"])
            < stamp(record["target_close_utc"])
            <= t
        ):
            continue
        if path.exists():
            results.append(json.loads(path.read_text()))
            continue
        matches = [
            x
            for x in rows
            if x["symbol"] == "SPY"
            and x["provider"] == record["provider"]
            and x["kind"] == "equity"
            and x["basis"] == "split adjusted"
            and x["session"] == "regular"
            and x["precision"] == "session"
            and stamp(x["observed"]) == stamp(record["target_close_utc"])
            and fresh(x, t)
        ]
        if len(matches) != 1:
            continue
        v = matches[0]["values"]
        p = record["probability_up"]
        actual = int(float(v["close"]) > float(v["open"]))
        results.append(
            publish(
                path,
                dict(
                    date=day,
                    probability=p,
                    actual=actual,
                    correct=int((p >= 0.5) == actual),
                    brier=(p - actual) ** 2,
                    observation=matches[0],
                    model=record["model_sha256"],
                ),
            )
        )
    if not results:
        return {"n": 0}
    df = pd.DataFrame(results).drop(columns="observation")
    df["accuracy"] = df.correct.expanding().mean()
    df["rolling20"] = df.correct.rolling(20, min_periods=1).mean()
    bins = df.groupby((df.probability * 10).astype(int).clip(upper=9)).agg(
        count=("actual", "size"),
        mean_prediction=("probability", "mean"),
        observed=("actual", "mean"),
    )
    return dict(
        n=len(df),
        accuracy=df.correct.mean(),
        brier=df.brier.mean(),
        series=df.to_dict("records"),
        calibration=bins.to_dict("records"),
    )
