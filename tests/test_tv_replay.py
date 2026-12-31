"""Synthetic OHLCV fixtures with explicit issue and delayed label clocks."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd
import numpy as np
from src import tv_replay as replay
from src.session_signals import score
from src.tv_chart import prepare

DAY = "2026-12-28"


def prices(day=DAY):
    idx = replay.grid(day)
    c = 100 + np.sin(np.arange(len(idx)) * 0.2)
    return pd.DataFrame(
        dict(
            open=c,
            close=c,
            high=c + 0.2,
            low=c - 0.2,
            volume=10.0,
            available=idx + pd.Timedelta("13s"),
        ),
        index=idx,
    )


class ReplayChecks(unittest.TestCase):
    def test_prefix_invariance_and_settlement(self):
        f = prices()
        cutoff = f.index[53]

        def snapshot(frame):
            data = replay.reconstructed(frame, DAY, cutoff)
            self.assertTrue(all(r["outcome"] is None for r in data[1]))
            payload, summary, valid = replay.view(data, DAY, "5m", ["doji"], "test")
            self.assertTrue(valid)
            self.assertTrue(
                all(e["time"] <= cutoff.timestamp() for e in payload["events"])
            )
            return prepare(payload), summary

        expected = snapshot(f)
        f.loc[f.index > cutoff, ["open", "close", "low", "high"]] *= 2
        self.assertEqual(expected, snapshot(f))
        self.assertEqual(expected, snapshot(f.loc[:cutoff]))
        data = replay.reconstructed(f, DAY, f.index[-1])
        self.assertEqual(len(data[1]), 77)
        self.assertTrue(all(r["outcome"] == 1 for r in data[1]))
        self.assertNotEqual(expected[1]["equity"], data[2][-1][1]["combined"]["equity"])

    def test_grid_and_training_guards(self):
        early = "2026-12-24"
        f = prices(early)
        self.assertEqual(len(f), 42)
        self.assertEqual(replay.grid(early, "1h")[-1], f.index[-1])
        with self.assertRaises(ValueError):
            replay.reconstructed(f, early, f.index[-1])
        with self.assertRaises(ValueError):
            replay.reconstructed(f.iloc[1:], early, f.index[-1], replay.RULE)
        with self.assertRaises(ValueError):
            replay.grid("2026-12-25")
        with patch.object(replay, "MODEL_SHA256", "bad"):
            with self.assertRaises(ValueError):
                replay.load_model()
        self.assertEqual(
            replay.reconstructed(f, early, f.index[-1], replay.RULE)[1], []
        )

    def test_delayed_pattern_confirmation_and_gaps(self):
        f = prices()
        f.iloc[18, f.columns.get_loc("available")] = f.index[-1] + pd.Timedelta("90s")
        payload, _, ok = replay.view((f, [], [], "prior"), DAY, "5m", ["doji"], "test")
        self.assertTrue(ok)
        patterns = [e for e in payload["events"] if e["kind"] == "pattern"]
        self.assertTrue(patterns)
        self.assertGreaterEqual(patterns[0]["time"], f.available.max().timestamp())
        payload, _, ok = replay.view(
            (f.drop(f.index[15]), [], [], "prior"), DAY, "5m", ["doji"], "test"
        )
        self.assertFalse(ok)
        self.assertFalse(any(e["kind"] == "pattern" for e in payload["events"]))

    def test_no_issue_before_receipt_or_outcome_before_availability(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            f = prices()
            t = f.index[0]
            received = t + pd.Timedelta("13s")
            issued = t + pd.Timedelta("20s")
            outcome_time = f.index[-1] + pd.Timedelta("3h")
            row = dict(
                kind="equity",
                symbol="SPY",
                session="regular",
                precision="5minute start",
                basis="split adjusted",
                provider="robinhood",
                validation="valid",
                ttl=None,
                observed=(t - replay.BAR).isoformat(),
                available=received.isoformat(),
                retrieved=received.isoformat(),
                values=f.drop(columns="available").iloc[0].to_dict(),
            )
            prediction = score(
                [row], replay.calendar(DAY, DAY).iloc[0], received, issued
            )
            for folder, value in [
                ("intraday", prediction),
                ("bar_receipts", dict(rows=[row], forecast=prediction)),
                (
                    "intraday_outcomes",
                    dict(
                        forecast_id=prediction["forecast_id"],
                        available=outcome_time.isoformat(),
                        final_up=1,
                    ),
                ),
            ]:
                path = root / folder / DAY / "1435.json"
                path.parent.mkdir(parents=True)
                path.write_text(json.dumps(value))
            self.assertTrue(replay.recorded(root, DAY, t)[0].empty)
            f0, records, *_ = replay.recorded(root, DAY, received)
            self.assertEqual(len(f0), 1)
            self.assertEqual(records, [])
            for current in [issued, f.index[-1], outcome_time - pd.Timedelta("1ns")]:
                predictions = replay.recorded(root, DAY, current)[1]
                self.assertEqual(len(predictions), 1)
                self.assertIsNone(predictions[0]["outcome"])
            self.assertEqual(
                replay.recorded(root, DAY, outcome_time)[1][0]["outcome"], 1
            )
            self.assertEqual(
                replay.recorded_steps(root, DAY, f.index, outcome_time)[-1],
                (f.index[-1], outcome_time),
            )
