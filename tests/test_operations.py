"""Synthetic clocks and prices only. No provider requests or external service changes."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
import pandas_market_calendars as mcal

from src import operations, shadow, session_signals
from src.providers.base_provider import Unavailable, observation


class ClockTests(unittest.TestCase):
    def test_holiday_dst_and_early_close(self):
        def jobs(t):
            return operations.plan(pd.Timestamp(t))[0]

        self.assertEqual(jobs("2026-12-25T16:00Z"), [])
        for t in ("2026-03-06T14:15Z", "2026-03-09T13:15Z"):
            self.assertIn("freeze", jobs(t))
        self.assertNotIn("intraday", jobs("2026-12-24T14:34Z"))
        self.assertIn("intraday", jobs("2026-12-24T14:35Z"))
        self.assertNotIn("intraday", jobs("2026-12-24T18:00Z"))
        self.assertIn("evaluate", jobs("2026-12-24T18:15Z"))
        self.assertIn("report", jobs("2026-12-24T18:30Z"))

    def test_confirmed_bar_and_missing_prefix(self):
        s = mcal.get_calendar("NYSE").schedule("2026-12-28", "2026-12-28").iloc[0]
        t = s.market_open + pd.Timedelta("5min")
        row = observation(
            "robinhood",
            "equity",
            "SPY",
            s.market_open,
            t,
            "split adjusted",
            "regular",
            dict(open=100, high=103, low=99, close=101, volume=40),
            precision="5minute start",
        )
        output = session_signals.score([row], s, t, t)
        self.assertEqual(output["minutes_left"], 385)
        self.assertEqual(output["price"], output["opening_sample"])
        for late in (t - pd.Timedelta("1s"), t + pd.Timedelta("5min")):
            with self.assertRaises(Unavailable):
                session_signals.score([row], s, late, late)
        with self.assertRaises(Unavailable):
            session_signals.score(
                [dict(row, available=s.market_open.isoformat())], s, t, t
            )

    def test_serialization_first_issue_and_independent_outcome(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            registry = root / "registry"
            dates = (
                mcal.get_calendar("NYSE")
                .schedule("2023-01-03", "2024-09-05")
                .market_close
            )
            rows = []
            for i, (day, t) in enumerate(dates.items()):
                rows.append(
                    observation(
                        "nexustrade",
                        "equity",
                        "SPY",
                        t,
                        t,
                        "split adjusted",
                        "regular",
                        dict(
                            open=100.0,
                            high=102.0,
                            low=98.0,
                            close=100 + np.sin(i),
                            volume=1000 + i,
                        ),
                        precision="session",
                    )
                )
            source = root / "fixture.csv"
            pd.DataFrame(
                [r["values"] for r in rows[:-2]], index=dates.index[:-2]
            ).to_csv(source, index_label="date")
            with patch("src.shadow.now", return_value=dates.iloc[-3]):
                run_id = shadow.freeze(source, registry)
                shadow.select(run_id, registry)
            cutoff = dates.iloc[-2] + pd.Timedelta("15min")
            with patch("src.shadow.now", return_value=cutoff):
                report = dict(rows=rows[:-1], snapshot="test")
                pred = shadow.daily(report, root, registry)
                self.assertTrue(pred["prospective_eligible"])
                self.assertEqual(pred, shadow.daily(report, root, registry))
                self.assertEqual(shadow.evaluate_shadow(dict(rows=rows), root), [])
            settled = shadow.evaluate_shadow(dict(rows=rows), root)
            self.assertEqual(len(settled), 1)
            rows[-1]["values"]["close"] = 99
            self.assertEqual(shadow.evaluate_shadow(dict(rows=rows), root), settled)
            (registry / run_id / "candidate.joblib").write_bytes(b"invalid")
            with self.assertRaisesRegex(ValueError, "mismatch"):
                shadow.load_version(run_id, registry)

    def test_mirror_preserves_frozen_records_and_rejects_future_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "collector"
            root = Path(directory) / "observer"
            (source / "forecasts").mkdir(parents=True)
            record = source / "forecasts" / "2025-01-02.json"
            record.write_text('{"revision":1}')
            path = source / "latest.json"
            data = dict(rows=[{}], snapshot="abc", retrieved="2025-01-01T16:00Z")
            path.write_text(json.dumps(data))
            operations.snapshot(source, root)
            record.write_text('{"revision":2}')
            operations.snapshot(source, root)
            self.assertEqual(
                json.loads((root / "forecasts" / record.name).read_text())["revision"],
                1,
            )
            path.write_text(json.dumps(dict(data, retrieved="2099-01-01T00:00Z")))
            with self.assertRaises(Unavailable):
                operations.snapshot(source, root)
