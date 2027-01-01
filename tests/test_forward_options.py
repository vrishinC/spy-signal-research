"""Synthetic option fixtures only. No provider or ledger calls."""

import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
import json
import pandas as pd
from src import forward_options as o

ISSUE = pd.Timestamp("2026-12-31T16:00Z")
LATER = ISSUE + pd.Timedelta("5s")
END = ISSUE + pd.Timedelta("60min")
CLOSE = pd.Timestamp("2026-12-31T21:00Z")


def book(t):
    rows = []
    u = t.isoformat()
    for side in ("call", "put"):
        for k in (99, 101):
            ask = 2.50 if (k == 99) == (side == "call") else 1.60
            rows.append(
                dict(
                    kind="chain",
                    provider="robinhood",
                    validation="valid",
                    observed=u,
                    retrieved=u,
                    ingested=u,
                    available=u,
                    symbol=f"SPY261231{side[0].upper()}{k * 1000:08d}",
                    values=dict(
                        multiplier=100,
                        deliverable=dict(symbol="SPY", shares=100, cash=0),
                        adjusted=False,
                        partial=False,
                        side=side,
                        expiration="2026-12-31",
                        strike=k,
                        spot=100,
                        spot_basis="raw",
                        spot_time=u,
                        bid=ask - 0.04,
                        ask=ask,
                        iv=0.2,
                        delta=0.5 if side == "call" else -0.5,
                        theta=-0.01,
                        gamma=0.1,
                        vega=0.2,
                        oi=10,
                        volume=6,
                        bid_size=4,
                        ask_size=3,
                    ),
                )
            )
    return rows


def fc(direction=1):
    return dict(
        price=100,
        model_version="fixture",
        issued_at_utc=ISSUE.isoformat(),
        target_end_utc=END.isoformat(),
        horizon="60m",
        probability_up=0.5 + direction * 0.3,
        expected_return=0.05 * direction,
    )


class Options(unittest.TestCase):
    def setUp(self):
        self.d = TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.root = Path(self.d.name)
        folder = self.root / "snapshots"
        folder.mkdir()
        for t in (ISSUE, LATER, LATER + pd.Timedelta("20s")):
            (folder / t.strftime("%Y%m%dT%H%M%S%fZ.json")).write_text(
                json.dumps(dict(retrieved=t.isoformat(), rows=book(t)))
            )

    def get(self, name, **kwargs):
        return next(
            r
            for r in o.evaluate(self.root, fc(o.PLANS[name][-1]), **kwargs)
            if r["signal"] == name
        )

    def enter(self, b, name, key="first"):
        r = self.get(name, shares=100, cash=20000)
        self.assertTrue(r["generated"], name)
        return b.open(
            key, r, self.root, LATER, [x["contract"] for x in r["details"]["legs"]]
        )

    def test_all_alternatives_and_boundaries(self):
        for name in o.PLANS:
            r = self.get(name, shares=100, cash=20000)
            self.assertTrue(r["generated"], name)
            d = r["details"]
            self.assertAlmostEqual(o.payoff(d, d["break_even"]), 0, places=6)
            for spot in (0, 99, 100, 101, 1000):
                self.assertGreaterEqual(o.payoff(d, spot) + d["max_loss"], -1e-6)
                if name != "BUY_CALL":
                    self.assertLessEqual(o.payoff(d, spot) - d["max_profit"], 1e-6)
            self.assertNotEqual(o.payoff(d, 100, ISSUE), o.payoff(d, 100, END, 0.2))

    def test_no_uncovered_call(self):
        self.assertEqual(self.get(o.CC, shares=99)["reason"], o.SHARES)
        b = o.OptionBook(shares=100)
        self.enter(b, o.CC)
        with self.assertRaisesRegex(ValueError, "INSUFFICIENT SHARES"):
            self.enter(b, o.CC, "other")
        r = b.settle("first", 101, END, early=True, assigned=True)
        self.assertTrue(r["assigned"])
        self.assertEqual(b.shares, 0)
        self.assertGreaterEqual(b.free_cash, 0)

    def test_put_collateral_and_pin(self):
        self.assertEqual(self.get(o.CSP, cash=9899)["reason"], o.CASH)
        b = o.OptionBook()
        d = self.enter(b, o.CSP)
        with self.assertRaisesRegex(ValueError, "INSUFFICIENT COLLATERAL"):
            self.enter(b, o.CSP, "other")
        with self.assertRaisesRegex(ValueError, "Pin"):
            b.settle("first", 99, CLOSE)
        r = b.settle("first", 98, CLOSE)
        self.assertEqual(b.shares, 100)
        self.assertAlmostEqual(r["pnl"], o.payoff(d, 98))
        self.assertAlmostEqual(b.cash + 9800, 10000 + r["pnl"])

    def test_legs_and_close(self):
        b = o.OptionBook()
        name = "BULL_PUT_CREDIT_SPREAD"
        r = self.get(name)
        with self.assertRaises(ValueError):
            b.open("one", r, self.root, LATER, [r["details"]["legs"][1]["contract"]])
        self.assertFalse(b.positions)
        self.enter(b, name)
        r = b.close("first", self.root, LATER + pd.Timedelta("20s"), 100)
        self.assertEqual(r["actions"], ["SELL_TO_CLOSE", "BUY_TO_CLOSE"])
        self.assertAlmostEqual(b.cash, 10000 + r["pnl"])
        self.assertLess(r["pnl"], 0)

    def test_expiry_spreads_conserve_cash(self):
        for name in list(o.PLANS)[4:]:
            for spot in [80, 100, 120]:
                b = o.OptionBook()
                d = self.enter(b, name)
                r = b.settle("first", spot, CLOSE)
                self.assertAlmostEqual(r["pnl"], o.payoff(d, spot))
                self.assertAlmostEqual(b.cash, 10000 + r["pnl"])

    def test_reject_missing_or_late_books(self):
        for t in [ISSUE + pd.Timedelta("1s"), ISSUE - pd.Timedelta("121s")]:
            self.assertFalse(o._books(book(t), ISSUE, END, 100))
        for k, v in [
            ("deliverable", {}),
            ("multiplier", 90),
            ("spot_basis", "adjusted"),
            ("partial", True),
            ("iv", float("nan")),
            ("bid_size", 0),
            ("ask", 100),
        ]:
            x = book(ISSUE)[0]
            x["values"][k] = v
            self.assertFalse(o._books([x], ISSUE, END, 100))
        with patch.object(o, "_history", side_effect=AssertionError):
            for f in [
                {},
                dict(fc(), horizon="next"),
                dict(fc(), target_end_utc=ISSUE.isoformat()),
            ]:
                rows = o.evaluate(self.root, f)
                self.assertEqual(len(rows), 8)
                self.assertFalse(any(r["generated"] for r in rows))

    def test_no_same_time_execution(self):
        b = o.OptionBook()
        with self.assertRaises(ValueError):
            b.open("first", self.get("BUY_CALL"), self.root, ISSUE, [])
        self.assertEqual(b.cash, 10000)
