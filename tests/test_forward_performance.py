"""Deterministic offline checks of development-only analytics."""

import unittest
import pandas as pd
from src.forward_performance import assess, classification, transition_summary, validate


def fixture():
    times = pd.date_range("2026-12-16 14:35Z", periods=4, freq="5min")
    return pd.DataFrame(
        dict(
            bar_end=times,
            training_cutoff_utc="2026-12-15T21:00Z",
            entry_utc=times + pd.Timedelta(minutes=5),
            target_end_utc=times + pd.Timedelta(minutes=15),
            session="2026-12-16",
            price=100.0,
            entry_price=101.0,
            exit_price=[102.0, 105.0, 105.0, 99.0],
            horizon="15m",
            trend_regime="Bullish trending",
            trend_sign=1,
            probability_up=0.71,
            expected_return=0.002,
            rsi=58.0,
            volume_ratio=1.5,
            macd=0.4,
            vwap_gap=0.001,
        )
    )


class StrategyPanel(unittest.TestCase):
    def test_costs_and_overlap(self):
        f = validate(fixture())
        report, groups, trades = assess(f.iloc[::-1])
        self.assertEqual(
            (
                report["Signals"],
                report["Round trips"],
                report["Wins"],
                report["Losses"],
            ),
            (4, 2, 1, 1),
        )
        self.assertEqual(report["Sessions"], 1)
        self.assertEqual(groups[0]["Trades"], 2)
        self.assertEqual(trades[0]["qty"], 19)
        self.assertAlmostEqual(report["Costs $"], 19 * (101 + 102 + 101 + 99) * 0.0003)
        self.assertAlmostEqual(report["Net %"], (-19 - report["Costs $"]) / 100)
        self.assertAlmostEqual(report["Always long %"], report["Net %"])
        self.assertLess(report["Closed drawdown %"], 0)
        self.assertIsNone(report["Daily mean / SD"])

    def test_controls_and_session_weights(self):
        d = validate(fixture().assign(ret_1=[0.01, -0.01, 0.01, 0.01]))
        report = assess(d)[0]
        self.assertEqual(report["Momentum %"], report["Always long %"])
        self.assertAlmostEqual(report["Reversal %"], 19 * (4 - 206 * 0.0003) / 100)
        f = d.assign(
            outcome=[1, 1, 1, 0], session=["a", "a", "a", "b"], probability_up=0.6
        )
        m = classification(f)
        self.assertAlmostEqual(m["Precision"], 0.5)
        self.assertAlmostEqual(m["Recall"], 1.0)
        self.assertAlmostEqual(m["F1"], 2 / 3)
        self.assertAlmostEqual(m["Calibration_error"], 0.1)
        with self.assertRaises(ValueError):
            classification(f.assign(outcome=2))

    def test_reject_bad_input(self):
        f = fixture()
        for bad in [
            pd.concat([f, f]),
            f.assign(training_cutoff_utc=f.bar_end),
            f.assign(entry_utc=f.bar_end),
            f.assign(exit_price=-1),
        ]:
            with self.assertRaises(ValueError):
                validate(bad)

    def test_no_executable_window(self):
        f = fixture()
        report, _, trades = assess(
            validate(f.assign(horizon="5m", target_end_utc=f.entry_utc))
        )
        self.assertFalse(trades)
        self.assertIsNone(report["Always long %"])
        self.assertIsNone(report["Win %"])

    def test_transition_expiration_and_session_reset(self):
        rows = [
            dict(
                scope="Intraday",
                issued_at_utc=f"2026-12-16T14:{minute}:00Z",
                forecast_id=str(minute),
                probability_up=0.8,
            )
            for minute in (10, 15, 40)
        ]
        summary = transition_summary(rows)
        self.assertEqual(
            (summary["Recorded"], summary["Defaults"], summary["30 min expiry"]),
            (3, 2, 1),
        )
        self.assertEqual(len(rows), 3)
