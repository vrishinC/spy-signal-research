"""Point-in-time, numerical, and cohort checks with deterministic test fixtures."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import joblib
import numpy as np
import pandas as pd
from scipy.special import expit
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from streamlit.testing.v1 import AppTest

from src import tv_ml as ml
from src.providers.base_provider import observation
from src.session_signals import score


class ForecastArchive(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        session = ml._sessions(2026).loc["2026-12-30"]
        self.slot = session.market_open + pd.Timedelta("5min")
        cutoff = self.slot + pd.Timedelta("121s")
        self.row = observation(
            "robinhood",
            "equity",
            "SPY",
            session.market_open,
            cutoff,
            "split adjusted",
            "regular",
            dict(open=100.0, low=99.0, high=102.0, close=101.0, volume=100),
            precision="5minute start",
        )
        self.record = score([self.row], session, cutoff, cutoff)
        self.record["paper"] = "Abstained. Delayed or empty bar."
        self.write("intraday/2026-12-30/1435.json", self.record)
        self.write(
            "bar_receipts/2026-12-30/1435.json",
            dict(forecast=self.record, rows=[self.row]),
        )
        self.result = dict(
            forecast_id=self.record["forecast_id"],
            final_up=0,
            remaining_up=1,
            available="2026-12-30T21:05:00Z",
        )
        self.write("intraday_outcomes/2026-12-30/1435.json", self.result)

    def write(self, name, values):
        p = self.root / name
        p.parent.mkdir(exist_ok=True, parents=True)
        p.write_text(json.dumps(values))

    def test_as_of_excludes_late_issue_and_settlement(self):
        self.assertEqual(ml.records(self.root, self.slot), [])
        (early,) = ml.records(self.root, "2026-12-30T21:04:59Z")
        self.assertIsNone(early["outcome"])
        self.assertTrue(early["eligible"])
        (mature,) = ml.records(self.root, self.result["available"])
        self.assertEqual(mature["outcome"], 0)
        self.assertFalse(mature["abstained"])
        self.assertAlmostEqual(
            ml.reconstruct(self.root, mature)["probability"],
            self.record["probability_up"],
            places=12,
        )

    def test_wrong_outcome_and_mismatched_bars(self):
        self.write(
            "intraday_outcomes/2026-12-30/1435.json",
            dict(self.result, forecast_id="other"),
        )
        self.write(
            "bar_receipts/2026-12-30/1435.json", dict(forecast=self.record, rows=[])
        )
        (record,) = ml.records(self.root, self.result["available"])
        self.assertIsNone(record["outcome"])
        self.assertFalse(record["eligible"])
        self.assertTrue(ml._cohort([record]).empty)
        with self.assertRaises(ValueError):
            ml.reconstruct(self.root, dict(record, model_version="changed"))

    def test_duplicate_id_and_abstention_attempts(self):
        self.write("intraday/2026-12-30/other.json", self.record)
        for version in ["alpha", "beta"]:
            self.write(
                f"abstentions/{version}/same.json",
                dict(
                    cutoff="2026-12-30T12:00Z",
                    target_date="2026-12-30",
                    reason="Missing data",
                ),
            )
        rows = ml.records(self.root, self.result["available"])
        self.assertEqual(len({r["forecast_id"] for r in rows}), 2)
        self.assertTrue(
            all(r["abstained"] and r["probability_up"] is None for r in rows)
        )

    def test_model_attribution_and_hash_guard(self):
        features = ["ret_1"]
        sample = pd.DataFrame({"ret_1": [-0.1, 0.1, -0.03, 0.025]})
        pipe = make_pipeline(StandardScaler(), LogisticRegression()).fit(
            sample, [0, 1, 0, 1]
        )
        version = "a" * 32
        dest = self.root / version
        dest.mkdir()
        artifact = dest / "candidate.joblib"
        model = dict(
            features=features, estimator=pipe, sigmoid=dict(slope=0.73, intercept=0.07)
        )
        joblib.dump(
            dict(
                probability_model=model,
                specification=dict(frozen_at_utc="2026-12-24T00:00Z"),
            ),
            artifact,
        )
        self.write(
            version + "/experiment.json",
            dict(
                experiment_id=version,
                artifact_sha256=ml.digest(artifact),
                source_checksums={},
                model_version="fixture",
                features=features,
            ),
        )
        bars = pd.DataFrame(
            dict(
                open=[100.0, 101.0],
                high=[102.0, 104.0],
                low=[99.0, 100.0],
                close=[100.0, 102.0],
                volume=[1.0, 2.0],
            ),
            index=pd.DatetimeIndex(["2026-12-28", "2026-12-29"], name="date"),
        )
        raw = 102.0 / 100.0 - 1
        z = (raw - pipe[0].mean_[0]) / pipe[0].scale_[0]
        effect = pipe[-1].coef_[0, 0] * z
        prob = expit(0.73 * (effect + pipe[-1].intercept_[0]) + 0.07)
        identity = dict(**bars.iloc[-1].to_dict(), ret_1=raw)
        row = dict(
            scope="Daily",
            experiment_id=version,
            model="fixture",
            model_sha256=ml.digest(artifact),
            cutoff="2026-12-30T13:00Z",
            feature_date="2026-12-29",
            probability_up=prob,
            standardized_inputs=dict(ret_1=z),
            contributions_log_odds=dict(ret_1=effect),
            input_sha256=hashlib.sha256(
                json.dumps(identity, sort_keys=True).encode()
            ).hexdigest(),
        )
        with (
            patch.object(ml, "_trusted_registry", return_value=self.root),
            patch.object(ml, "prices", return_value=bars),
            patch.object(ml, "_inputs", return_value=[]),
        ):
            report = ml.reconstruct(self.root, row)
            self.assertAlmostEqual(report["probability"], prob, places=12)
            self.assertNotEqual(report["raw_probability"], prob)
            with self.assertRaisesRegex(ValueError, "mismatch"):
                ml.reconstruct(
                    self.root,
                    dict(row, contributions_log_odds=dict(ret_1=effect + 0.01)),
                )
            artifact.write_bytes(b"altered")
            with self.assertRaisesRegex(ValueError, "artifact mismatch"):
                ml.reconstruct(self.root, row)

    def test_issue_counts_do_not_overweight_one_session(self):
        view = pd.DataFrame(
            dict(
                date=["d1", "d1", "d2"],
                issue=["a", "b", "c"],
                model="one",
                actual=[1, 1, 0],
                probability=[0.9, 0.7, 0.8],
            )
        )
        self.assertAlmostEqual(ml.scores(view)["accuracy"], 0.5)
        two = view.iloc[1:].assign(model="two")
        matched = ml.match(pd.concat([view, two]), ["one", "two"])
        self.assertEqual(set(matched.issue), {"b", "c"})
        self.assertEqual(len(matched), 4)
        with self.assertRaises(ValueError):
            ml.match(pd.concat([view, view]), ["one"])

    def test_render_single_class_archive(self):
        with patch.object(
            ml, "now", return_value=pd.Timestamp(self.result["available"])
        ):
            app = AppTest.from_string(
                f"from src.tv_ml import render_performance\nfrom pathlib import Path\nrender_performance(Path({str(self.root)!r}))"
            ).run(timeout=15)
            app.radio[0].set_value("Intraday shadow").run(timeout=15)
            self.assertFalse(app.exception)
            self.assertEqual(app.metric[0].value, "1")
