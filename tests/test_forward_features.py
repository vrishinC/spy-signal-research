"""Deterministic fixtures for the completed-bar feature contract."""

import unittest
import pandas as pd
import numpy as np

from src.forward_features import build, GROUPS, regime, regime_table, evidence


def bars():
    idx = pd.DatetimeIndex(
        [
            t
            for d in ("2026-12-21", "2026-12-22", "2026-12-23")
            for t in pd.date_range(d + " 14:35", periods=78, freq="5min", tz="UTC")
        ]
    )
    i = np.arange(len(idx))
    c = 100 + i * 0.1 + np.sin(i * 0.33)
    return pd.DataFrame(
        dict(
            close=c,
            open=c - 0.01,
            high=c + 0.2,
            low=c - 0.2,
            volume=1000 + i,
            available=idx + pd.Timedelta("5s"),
        ),
        index=idx,
    )


class Forward(unittest.TestCase):
    def test_causal_groups_and_regimes(self):
        b = bars()
        before = build(b.iloc[:210])
        b.iloc[210:, 0:5] *= 2
        b["label"] = 1
        after = build(b)
        self.assertEqual(list(before), sum(GROUPS.values(), []))
        pd.testing.assert_frame_equal(before, after.iloc[:210])
        pd.testing.assert_frame_equal(
            regime_table(before), regime_table(after).iloc[:210]
        )
        self.assertTrue(np.isfinite(before.iloc[-1]).all())
        self.assertEqual(
            regime(before), regime_table(before).iloc[-1].dropna().tolist()
        )
        self.assertIn("adx", evidence(before))
        self.assertEqual(regime(before.iloc[:1]), [])

    def test_late_receipts_and_grid(self):
        b = bars().iloc[:80]
        with self.assertRaises(ValueError):
            build(b, as_of=b.index[-1])
        f = build(b, as_of=b.available.iloc[-1])
        self.assertAlmostEqual(f.vwap_gap.iloc[78], 0)
        self.assertTrue(pd.isna(build(b.drop(b.index[78])).vwap_gap.iloc[-1]))
        with self.assertRaises(ValueError):
            build(b.iloc[::-1])

    def test_states(self):
        f = pd.DataFrame(
            dict(
                trend_sign=[1, -1, 0],
                volatility_ratio=[1.2, 0.99, 1.0],
                volatility_change=[1.21, 0.79, 1.0],
            )
        )
        self.assertEqual(
            regime(f.iloc[:1]),
            ["Bullish trending", "High volatility", "Volatility expansion"],
        )
        self.assertEqual(
            regime(f.iloc[:2]),
            ["Bearish trending", "Low volatility", "Volatility contraction"],
        )
        self.assertEqual(regime(f), ["Sideways", "Low volatility"])
