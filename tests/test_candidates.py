"""Offline adversarial controls for matched candidate evaluation."""

import unittest
import numpy as np
import pandas as pd

from src.candidates import nested, summarize, features
from src.correlation_study import bootstrap_means, holm, screen, WINDOWS


class CandidateControls(unittest.TestCase):
    def test_purge_and_blind_scoring(self):
        idx = pd.bdate_range("2020-01-01", periods=352)
        frame = pd.DataFrame(
            dict(
                target_date=idx[1:],
                target=np.arange(351) % 2,
                ret_5=np.sin(np.arange(351)),
            ),
            index=idx[:-1],
        )
        training = frame.iloc[:320].copy()
        test = frame.iloc[321:].copy()
        original = nested(training, test, ["ret_5"])
        changed = nested(training, test.assign(target=1 - test.target), ["ret_5"])
        np.testing.assert_array_equal(original[0], changed[0])
        np.testing.assert_array_equal(original[1], changed[1])
        self.assertEqual(original[-1], changed[-1])
        training.loc[training.index[129], "target_date"] = idx[131]
        with self.assertRaisesRegex(ValueError, "overlap"):
            nested(training, test, ["ret_5"])

    def test_labels_and_future_returns_excluded(self):
        frame = pd.DataFrame(
            columns=[
                "target",
                "target_date",
                "next_return",
                "pattern_flag",
                "context_HYG_return",
                "ret_5",
            ]
        )
        cols = features(frame)["H_regime"]
        self.assertFalse(set(cols) & {"target", "target_date", "next_return"})
        self.assertTrue({"pattern_flag", "context_HYG_return", "ret_5"}.issubset(cols))

    def test_drop_a_prediction_rejected(self):
        dates = pd.bdate_range("2020-01-01", periods=23)
        fixture = pd.DataFrame(
            dict(
                date=dates[:-1],
                target_date=dates[1:],
                target="open_to_close",
                actual=np.arange(22) % 2,
                model="A_prior",
                probability=0.5,
                fold=1,
                trend="up",
                vol=1.0,
            )
        )
        with self.assertRaisesRegex(ValueError, "Unmatched"):
            summarize(pd.concat([fixture, fixture.iloc[1:].assign(model="B_price")]))

    def test_circular_blocks_include_tail(self):
        values = np.arange(53, dtype=float)
        samples = bootstrap_means(values, block=21, draws=12)
        rng = np.random.default_rng(42)
        expected = []
        for starts in rng.integers(0, 53, (12, 3)):
            idx = np.concatenate([(s + np.arange(21)) % 53 for s in starts])[:53]
            expected.append(values[idx].mean())
        np.testing.assert_allclose(samples, expected)
        np.testing.assert_allclose(
            holm([0.02, 0.001, 0.7, 0.015]), [0.045, 0.004, 0.7, 0.045]
        )

    def test_rolling_gap_and_prefix_invariance(self):
        idx = pd.bdate_range("2020-01-01", periods=285)
        rng = np.random.default_rng(42)
        prices = pd.DataFrame({"close": 100 + rng.normal(size=len(idx))}, index=idx)
        x = pd.DataFrame(
            {
                key: rng.normal(size=len(idx))
                for key in [
                    "context_QQQ_return",
                    "options_atm_iv_30",
                    "options_put_call_skew_25d",
                    "options_log_put_call_volume",
                    "volume_ratio_20",
                ]
            },
            index=idx,
        )
        vix = prices.close.drop(idx[100])
        _, rolling, _ = screen(x, prices, vix)
        self.assertEqual(set(rolling.window), set(WINDOWS))
        five = rolling.loc[(rolling.feature == "VIX") & (rolling.window == 5)]
        self.assertFalse(five.date.isin(idx[100:106]).any())
        self.assertIn(idx[106], set(five.date))
        prices.loc[idx[270] :, "close"] *= 1.1
        _, revised, _ = screen(x, prices, vix)
        before = lambda table: table[table.date < idx[270]].reset_index(drop=True)
        pd.testing.assert_frame_equal(before(rolling), before(revised))
