"""Offline tests for the independent replay stream."""

import unittest
import pandas as pd
from src.forward_replay import historical, simulate, recorded_events


class ForwardReplayChecks(unittest.TestCase):
    def setUp(self):
        self.day = "2026-12-24"
        self.times = pd.date_range("2026-12-24T14:35Z", periods=4, freq="5min")
        self.frame = pd.DataFrame(
            dict(close=[100.0, 101.0, 102.0, 103.0], volume=50.0), index=self.times
        )
        self.study = pd.DataFrame(
            [
                dict(
                    session=self.day,
                    horizon="15m",
                    bar_end=self.times[0],
                    entry_utc=self.times[1],
                    target_end_utc=self.times[3],
                    model_version="fixture",
                    training_cutoff_utc="2026-12-23T21:00Z",
                    probability_up=0.8,
                    expected_return=0.01,
                    baseline_probability=0.51,
                    regime="Bullish trending",
                    trend_sign=1,
                    rsi=57,
                    volume_ratio=1.1,
                    macd=1,
                    vwap_gap=0.002,
                    breakout=0,
                    price=100.0,
                    exit_price=100000,
                    outcome=0,
                )
            ]
        )

    def at(self, i):
        clock = self.times[i]
        rows = historical(self.study, self.frame, self.day, "15m", clock)
        return rows, *simulate(rows, self.frame, clock)

    def test_management_waits_for_next_mark(self):
        rows = self.at(3)[0]
        second = dict(
            rows[0],
            forecast_id="later",
            bar_end=self.times[1],
            issued_at_utc=self.times[1],
            entry_utc=self.times[2],
            target_end_utc=self.times[3] + pd.Timedelta("5min"),
            price=101,
            probability_up=0.2,
        )
        events, history = simulate(
            rows + [second], self.frame, self.times[1], manage=True
        )
        self.assertEqual(history[-1]["shares"], 19)
        self.assertEqual(events[-1]["name"], "SELL SPY · research")
        _, history = simulate(rows + [second], self.frame, self.times[2], manage=True)
        self.assertEqual(history[-1]["shares"], 0)
        events, _ = simulate(
            rows + [dict(second, probability_up=0.6)],
            self.frame,
            self.times[1],
            manage=True,
        )
        self.assertEqual(events[-1]["name"], "HOLD · research")

    def test_issue_fill_exit(self):
        rows, events, history = self.at(0)
        self.assertNotIn("exit_price", rows[0])
        self.assertIsNone(rows[0]["outcome"])
        self.assertEqual(history[-1]["equity"], 10000)
        self.assertEqual([e["kind"] for e in events], ["equityUp"])
        self.assertEqual(self.at(1)[2][-1]["shares"], 19)
        rows, events, history = self.at(3)
        self.assertEqual(rows[0]["outcome"], 1)
        self.assertEqual([e["kind"] for e in events], ["equityUp", "buy", "sell"])
        self.assertEqual(history[-1]["shares"], 0)
        self.assertAlmostEqual(history[-1]["equity"], 10000 + 19 * (2 - 0.0003 * 204))

    def test_no_future_repaint_and_training_guard(self):
        expected = self.at(1)
        self.frame.loc[self.times[2] :, "close"] = 1.0
        self.assertEqual(expected, self.at(1))
        self.study.loc[0, "training_cutoff_utc"] = "2026-12-24T15:00Z"
        with self.assertRaises(ValueError):
            self.at(0)

    def test_rejected_options_do_not_become_signals(self):
        rows = self.at(0)[0]
        option = dict(
            generated=False,
            signal="BUY_CALL",
            reason="missing deliverables",
            status="Ineligible",
        )
        rows[0].update(decision=dict(option, signal="NO_TRADE"), options=[option])
        self.assertEqual(
            [e["kind"] for e in recorded_events(rows, True)], ["wait", "abstain"]
        )
        self.assertEqual([e["kind"] for e in recorded_events(rows, False)], ["wait"])
