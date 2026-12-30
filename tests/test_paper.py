"""Offline execution fixtures. No historical or prospective claims."""

import sqlite3
import tempfile
from pathlib import Path
import unittest

from src.paper import PaperBook, Limits, option_fill


class PaperTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "intraday.sqlite"
        self.t = "2025-07-03T"
        self.book = PaperBook(self.path)

    def step(self, minute, bid, signals=None, **kwargs):
        return self.book.step(
            self.t + minute + ":00Z", bid, bid + 0.02, signals or {}, **kwargs
        )

    def test_costs_independent_reconciliation_and_restart(self):
        self.step("13:35", 99, {"prior": True})
        self.assertFalse(self.book.summary()["prior"]["position"])
        self.book = PaperBook(self.path)
        states = self.step("13:40", 100, {"prior": False})
        self.assertEqual(states["prior"]["position"], 1)
        self.assertAlmostEqual(states["prior"]["cash"], 10000 - 100.02 * 1.0001 - 0.005)
        self.assertAlmostEqual(states["prior"]["equity"], states["prior"]["cash"] + 100)
        self.step("13:45", 101)
        self.step("13:45", 101)
        with self.assertRaises(ValueError):
            self.step("13:45", 100)
        with self.assertRaises(ValueError):
            self.step("13:36", 101)
        read = PaperBook(self.path, readonly=True)
        self.assertTrue(read.reconcile())
        s = read.summary()
        pnl = 101 * 0.9999 - 100.02 * 1.0001 - 0.01
        self.assertAlmostEqual(s["prior"]["realized"], pnl)
        self.assertAlmostEqual(s["prior"]["equity"], 10000 + pnl)
        self.assertAlmostEqual(s["prior"]["costs"], 1 - pnl)
        self.assertEqual(s["prior"]["trades"], 1)
        self.assertEqual(s["prior"]["win_rate"], 1)
        self.assertEqual(s["buy_hold"]["position"], 1)
        self.assertEqual(s["cash"]["equity"], 10000)
        self.assertEqual(len(read.curve()), 18)
        with self.assertRaises(PermissionError):
            read.step(self.t + "13:50:00Z", 1, 2, {})
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE ticks SET events='[]' WHERE rowid=1")
        with self.assertRaises(ArithmeticError):
            self.book.reconcile()

    def test_closure_and_off_session(self):
        self.step("16:35", 100, {"technical": True})
        self.step("16:40", 100)
        self.step("16:50", 101)
        state = self.step("16:55", 101)["technical"]
        self.assertEqual(state["position"], 0)
        with self.assertRaises(ValueError):
            self.step("17:05", 100)
        with self.assertRaises(ValueError):
            self.book.step("2025-07-04T15:00:00Z", 100, 100.01, {})

    def test_emergency_halt_and_missing_exit(self):
        self.step("16:35", 700, {"combined": True})
        self.step("16:40", 700)
        self.step("16:45", 701, halt=True)
        self.assertTrue(self.book.summary()["combined"]["halted"])
        self.assertEqual(
            self.step("16:50", 701, {"combined": True})["combined"]["position"], 0
        )
        self.assertFalse(
            self.step("16:55", 701, {"combined": True})["combined"]["pending"]
        )

    def test_stop_and_depth(self):
        self.step("13:35", 700, {"options": True})
        self.step("13:40", 700)
        s = self.step("13:45", 400, {"options": True})["options"]
        self.assertTrue(s["halted"])
        self.assertEqual(s["pending"]["side"], "SELL")
        self.assertLess(self.step("13:50", 399)["options"]["realized"], -300)
        self.book = PaperBook(self.path.with_name("small.sqlite"), Limits(shares=2))
        self.step("13:35", 700, {"prior": True})
        self.assertFalse(self.step("13:40", 700)["prior"]["position"])
        self.assertIn("rejected", [e["status"] for e in self.book.journal()])

    def test_delay_and_exposure(self):
        self.book = PaperBook(
            self.path.with_name("delay.sqlite"),
            Limits(delay_seconds=301, exposure=0.01),
        )
        self.step("13:35", 101, {"prior": True})
        self.assertTrue(self.step("13:40", 101)["prior"]["pending"])
        self.assertFalse(self.step("13:45", 101)["prior"]["position"])
        with self.assertRaises(ValueError):
            PaperBook(self.book.path, Limits())
        self.assertTrue(PaperBook(self.book.path).reconcile())

    def test_missing_close_does_not_invent_exit(self):
        self.step("16:35", 700, {"technical": True})
        self.step("16:40", 700)
        self.t = "2025-07-07T"
        s = self.step("13:35", 680, {"technical": True})["technical"]
        self.assertTrue(s["outstanding_exit"])
        self.assertEqual(s["pending"]["side"], "SELL")
        self.assertEqual(s["realized"], 0)
        self.assertLess(self.step("13:40", 680)["technical"]["realized"], -20)
        self.assertTrue(self.book.reconcile())

    def test_bad_inputs(self):
        for bid, ask in [(1, 0.99), (float("nan"), 1), (0, 0), (2, float("inf"))]:
            with self.assertRaises(ValueError):
                self.book.step(self.t + "13:35:00Z", bid, ask, {})
        with self.assertRaises(ValueError):
            self.step("13:35", 101, available=self.t + "13:40:00Z")
        with self.assertRaises(ValueError):
            self.step("13:35", 101, {"cash": True})

    def test_options_standard_identity_availability_and_liquidity(self):
        sym = "SPY250703C00600000"
        contract = dict(
            symbol=sym,
            expiration="2025-07-03",
            strike=600,
            right="C",
            multiplier=100,
            standard=True,
            tradable=True,
            available=self.t + "13:30:00Z",
        )
        quote = dict(
            symbol=sym,
            bid=2.0,
            ask=2.10,
            bid_size=2,
            ask_size=1,
            at=self.t + "13:36:00Z",
            available=self.t + "13:36:02Z",
        )

        def execute(c, q, buy=True):
            return option_fill(sym, c, q, submitted=self.t + "13:35:00Z", buy=buy)

        self.assertAlmostEqual(execute(contract, quote)["cash_change"], -212.65)
        self.assertAlmostEqual(execute(contract, quote, False)["cash_change"], 197.35)
        for change in [
            dict(multiplier=10),
            dict(standard=False),
            dict(expiration="2025-07-02"),
            dict(strike=590),
            dict(tradable=False),
        ]:
            with self.assertRaises(ValueError):
                execute({**contract, **change}, quote)
        for change in [
            dict(ask_size=0),
            dict(ask=5),
            dict(at=self.t + "13:35:00Z"),
            dict(symbol="QQQ"),
        ]:
            with self.assertRaises(ValueError):
                execute(contract, {**quote, **change})
