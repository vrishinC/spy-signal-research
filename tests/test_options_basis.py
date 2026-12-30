"""Synthetic contracts isolate normalization and timing regressions."""
import io
import unittest

import numpy as np
import pandas as pd

from direction_model import chain_features, eligible_chain, normalized_chain
from src.options_surface import surface


class BasisTests(unittest.TestCase):
    def setUp(self):
        self.prices = pd.DataFrame(
            {"close": [50.0, 55.0], "unadjusted_close": [100.0, 110.0]},
            index=pd.date_range("2024-01-02", periods=2, name="date"),
        )
        self.rows = pd.DataFrame(
            [
                dict(date="2024-01-02", expiration="2024-02-01", strike=k, type=t,
                     bid=1, ask=1.1, volume=3, iv=k / 500, delta=d,
                     ticker=f"O:SPY240201{t}{k * 1000:08d}")
                for k in [50, 100]
                for t, d in [("P", -0.25), ("C", 0.25)]
            ]
        )

    def csv(self, **changes):
        return io.StringIO(self.rows.assign(**changes).to_csv(index=False))

    def test_atm_uses_raw_spot_and_ignores_future_adjustments(self):
        for factor in [1, 2, 0.8]:
            p = self.prices.assign(close=self.prices.close * factor)
            self.assertAlmostEqual(chain_features(self.csv(), p).atm_iv_30.iloc[0], 0.2)
        self.assertFalse(eligible_chain(self.csv(), self.prices).spot.ne(100).any())

    def test_mismatched_contract_metadata(self):
        for change in [
            {"strike_basis": "adjusted"}, {"multiplier": 50}, {"adjusted": True},
            {"underlying_close": 50}, {"ticker": "O:SPY1240201P00050000"},
            {"strike": [49, 50, 100, 100]}, {"date": "2024-01-02 10:00:00"},
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                eligible_chain(self.csv(**change), self.prices)
        for invalid in [0, np.inf, np.nan, -1]:
            with self.assertRaises(ValueError):
                eligible_chain(self.csv(), self.prices.assign(unadjusted_close=invalid))
        with self.assertRaises(ValueError):
            eligible_chain(self.csv(), self.prices[["close"]].assign(price_basis="adjusted"))

    def test_timestamps_and_publication(self):
        times = dict(observed="2024-01-02T16:00:00-05:00", published="2024-01-02T21:01Z",
                     retrieved="2024-01-02T21:03Z", available="2024-01-02T21:04Z")
        cutoff = "2024-01-02T21:04:00Z"
        self.assertEqual(len(normalized_chain(self.csv(**times), self.prices, cutoff=cutoff)), 4)
        for override in [None, {"published": "2024-01-02T20:59Z"},
                         {"retrieved": "2024-01-02T21:02"}, {"available": "2024-01-02T21:05Z"},
                         {"observed": "2024-01-02T00:00Z"}, {"observed": "2024-01-02T16:00Z"}]:
            with self.subTest(override=override), self.assertRaises(ValueError):
                data = self.csv() if override is None else self.csv(**(times | override))
                normalized_chain(data, self.prices, cutoff=cutoff)

    def test_sample_exposures_and_missing_oi(self):
        _, out = surface(self.csv(open_interest=[1, 3, 4, 2], gamma=.1), self.prices)
        row = out.loc[(self.prices.index[0], "8_30d")]
        self.assertAlmostEqual(row.open_interest_strike_hhi, .52)
        self.assertAlmostEqual(row.delta_shares, 0)
        self.assertAlmostEqual(row.gamma_shares_1pct, 100)
        self.assertTrue(out.loc[self.prices.index[1]].isna().all().all())
        _, out = surface(self.csv(open_interest=[1, 3, np.nan, 2]), self.prices)
        self.assertTrue(out[["open_interest", "put_call_open_interest", "delta_shares",
                             "open_interest_strike_hhi"]].isna().all().all())

    def test_distinct_tenors_and_original_universe(self):
        self.rows = self.rows.drop(columns="ticker")
        expiries = ["2024-01-02", "2024-01-09", "2024-01-10", "2024-02-02"]
        _, out = surface(self.csv(expiration=expiries), self.prices)
        self.assertEqual(out.loc[self.prices.index[0]].contracts.tolist(), [1] * 4)
        self.assertEqual(eligible_chain(self.csv(expiration=expiries), self.prices).dte.tolist(), [7, 8, 31])
