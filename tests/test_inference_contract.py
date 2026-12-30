import unittest
from io import StringIO

import numpy as np
import pandas as pd
import pandas_market_calendars as mcal

from src.feature_engineering import build_frame
from src.inference import inference_frame
from src.nexus_live import LiveDataError


class InferenceContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        calendar = mcal.get_calendar("NYSE").schedule("2025-01-02", "2025-06-30")
        dates = calendar.index.rename("date")
        close = 100 + np.sin(np.arange(len(dates)))
        cls.prices = pd.DataFrame(
            dict(
                open=100.0,
                high=102.0,
                low=98.0,
                close=close,
                volume=1000.0,
                unadjusted_close=close,
            ),
            index=dates,
        )
        cls.cutoff = calendar.iloc[-1].market_close + pd.Timedelta("1h")
        cls.chain = pd.DataFrame(
            [
                dict(
                    date=dates[-2],
                    expiration=dates[-2] + pd.Timedelta("30d"),
                    strike=100,
                    type=side,
                    bid=1.0,
                    ask=1.1,
                    volume=10,
                    iv=0.21,
                    delta=delta,
                    provider="fixture",
                    observed=calendar.iloc[-2].market_close,
                    published=cls.cutoff,
                    retrieved=cls.cutoff,
                    available=cls.cutoff,
                )
                for side, delta in [("call", 0.5), ("put", -0.5)]
            ]
        )
        cls.bundle = dict(
            config=dict(pattern_lookback=15, option_lag_sessions=1),
            probability_model=dict(
                features=[
                    "ret_1",
                    "technical_rsi_14",
                    "pattern_bull_flag",
                    "options_atm_iv_30",
                ]
            ),
        )

    def test_parity_with_lagged_options_and_nondefault_lookback(self):
        data = self.chain.to_csv(index=False)
        historical, _, _ = build_frame(
            self.prices, StringIO(data), config=self.bundle["config"]
        )
        live = inference_frame(self.prices, self.bundle, self.cutoff, StringIO(data))
        np.testing.assert_allclose(live.iloc[-1], historical[live.columns].iloc[-1])
        self.assertAlmostEqual(live.iloc[-1].options_atm_iv_30, 0.21)

    def test_unknown_late_stale_or_missing_options_pause(self):
        for chain in [
            self.chain.drop(columns=["retrieved"]),
            self.chain.assign(available=self.cutoff + pd.Timedelta("1s")),
            self.chain.iloc[:1],
            self.chain.assign(observed=self.cutoff),
        ]:
            with self.assertRaises(LiveDataError):
                inference_frame(
                    self.prices,
                    self.bundle,
                    self.cutoff,
                    StringIO(chain.to_csv(index=False)),
                )

    def test_no_label_or_return_can_be_requested(self):
        for col in ["target", "next_return", "target_date"]:
            with self.assertRaises(LiveDataError):
                inference_frame(
                    self.prices,
                    dict(probability_model=dict(features=[col])),
                    self.cutoff,
                )
