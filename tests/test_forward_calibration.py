import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd
from src.forward_calibration import baseline, diagnostics, digest, fold
from src.intraday import probability_up


class Calibration(unittest.TestCase):
    def test_extreme_probability(self):
        model = json.loads(
            (
                Path(__file__).resolve().parents[1] / "models/spy_intraday_model.json"
            ).read_text()
        )
        p = probability_up(model, 723.19, 726.81, 20)
        self.assertAlmostEqual(p, 0.0015721550599925894)
        self.assertLess(p, probability_up(model, 723.19, 726.81, 120))

    def test_each_session_weighted_once(self):
        f = pd.DataFrame(dict(day=[1, 1, 1, 2], label=[1, 1, 1, 0], test=[0.7] * 4))
        score = diagnostics(f, "test")
        self.assertAlmostEqual(score["accuracy"], 0.5)
        self.assertAlmostEqual(score["brier"], 0.29)
        self.assertIsNone(score["slope"])

    def test_retroactive_changes_do_not_affect_estimates(self):
        data = pd.DataFrame(
            dict(
                day=[1, 2, 3],
                label=[1, 0, 1],
                price=[100, 99, 102],
                anchor=[100] * 3,
                minutes_left=[10] * 3,
                signal=[0, -1, 2],
                above=[1, 0, 1],
                momentum=[1, 0, 1],
                clock=["15:50"] * 3,
                increment=[0.01, -0.01, 0.03],
                gap=[0, -0.01, 0.02],
            )
        )
        expected = fold(data[:2], data[2:])
        altered = fold(data[:2], data[2:].assign(label=0, increment=-0.10))
        pd.testing.assert_frame_equal(
            expected.iloc[:, len(data.columns) :], altered.iloc[:, len(data.columns) :]
        )
        with self.assertRaises(ValueError):
            fold(data, data[2:])

    def test_baseline_cutoff_and_model(self):
        with TemporaryDirectory() as d:
            root = Path(d) / "data/market_research"
            a = Path(d) / "runs/forward/calibration.json"
            a.parent.mkdir(parents=True)
            r = dict(scope="Intraday", target_date="2026-12-31", model_version=digest())
            self.assertIsNone(baseline(root, r))
            a.write_text(
                json.dumps(dict(digest=digest(), prior=0.48, through="2026-12-24"))
            )
            self.assertEqual(baseline(root, r), 0.48)
            self.assertIsNone(baseline(root, dict(r, target_date="2026-12-24")))
            self.assertIsNone(baseline(root, dict(r, model_version="other")))
