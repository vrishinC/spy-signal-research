"""Adversarial cases for the independent archive auditor."""

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from src.validation import adjust, check_labels, interval, ledger, metrics


class IndependentAudit(unittest.TestCase):
    def test_overnight_gap_flips_label_and_missing_session_is_rejected(self):
        prices = pd.DataFrame(
            {"open": [8, 12, 15], "close": [9, 10, 16]},
            index=["2024-06-07", "2024-06-10", "2024-06-11"],
        )
        pred = pd.DataFrame(
            {"date": ["2024-06-07"], "target_date": ["2024-06-10"], "actual": [0]}
        )
        check_labels(pred, prices, "open_to_close")
        with self.assertRaisesRegex(ValueError, "Incorrect realized"):
            check_labels(pred, prices, "close_to_close")
        pred.target_date = "2024-06-11"
        with self.assertRaisesRegex(ValueError, "Wrong target date"):
            check_labels(pred, prices, "open_to_close")

    def test_bars_do_not_overweight_long_sessions(self):
        result = metrics([1] * 10 + [0], [0.7] * 11, pd.Series(["A"] * 10 + ["B"]))
        self.assertAlmostEqual(result["accuracy"], 0.5)
        self.assertAlmostEqual(result["log_loss"], -0.5 * np.log(0.7 * 0.3))
        self.assertEqual(result["tn_fp_fn_tp"], [0, 1, 0, 10])

    def test_holm_is_monotone_and_zero_difference_retains_null(self):
        family = {"a": {"p": 0.011}, "b": {"p": 0.012}, "c": {"p": 0.8}}
        adjust(family)
        self.assertAlmostEqual(family["b"]["holm"], 0.033)
        self.assertEqual(interval(np.zeros(25), 5)["p"], 1)
        with self.assertRaises(ValueError):
            interval(np.ones(4), 5)

    def test_impossible_unlogged_cash_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.sqlite"
            db = sqlite3.connect(path)
            db.executescript(
                "CREATE TABLE settings(id INTEGER, value TEXT); INSERT INTO settings VALUES(1,'{}'); CREATE TABLE ticks(at TEXT,quote TEXT,states TEXT,events TEXT);"
            )
            t = "2026-12-28T15:00:00Z"
            db.execute(
                "INSERT INTO ticks VALUES(?,?,?,?)",
                (
                    t,
                    json.dumps({"at": t, "bid": 99, "ask": 100}),
                    json.dumps({"cash": {"cash": 10001}}),
                    "[]",
                ),
            )
            db.commit()
            db.close()
            with self.assertRaisesRegex(ValueError, "Accounting mismatch"):
                ledger(path)

    def test_paper_signal_uses_three_previous_closes_and_restarts_cleanly(self):
        from unittest.mock import patch
        import pandas_market_calendars as mcal
        from src import session_signals
        from src.providers.base_provider import observation

        session = mcal.get_calendar("NYSE").schedule("2026-12-28", "2026-12-28").iloc[0]
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(session_signals, "Gateway"),
            patch.object(session_signals, "RobinhoodProvider"),
            patch.object(session_signals, "ProviderManager") as manager,
        ):
            root = Path(tmp)
            rows = []
            for i, price in enumerate([90.0, 110.0, 115.0, 100.0, 120.0]):
                at = session.market_open + pd.Timedelta(minutes=5 * i)
                cutoff = at + pd.Timedelta(minutes=5)
                rows.append(
                    observation(
                        "robinhood",
                        "equity",
                        "SPY",
                        at,
                        cutoff,
                        "split adjusted",
                        "regular",
                        dict(open=100.0, low=80.0, high=130.0, close=price, volume=200),
                        precision="5minute start",
                    )
                )
                manager.return_value.get.return_value = rows
                with patch.object(session_signals, "now", return_value=cutoff):
                    first = session_signals.poll(session, paper=True, root=root)
                    self.assertEqual(
                        first, session_signals.poll(session, paper=True, root=root)
                    )
            db = sqlite3.connect(root / "paper.sqlite")
            signals = [
                json.loads(r[0])["signals"].get("technical")
                for r in db.execute("select quote from ticks order by at")
            ]
            db.close()
            self.assertEqual(signals, [None, None, None, False, True])
            self.assertEqual(ledger(root / "paper.sqlite")["fills"], 2)
