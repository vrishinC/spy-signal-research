"""A synthetic paper fixture on a regular NYSE trading day."""

import tempfile
import unittest
from pathlib import Path

from src.paper import PaperBook, INITIAL
from src.tv_portfolio import ledger, trade_events, summarize
from src.tv_chart import prepare


class PortfolioViews(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "paper.sqlite"
        self.book = PaperBook(self.path)
        for minute, price, signal in [
            (35, 100, True),
            (40, 101, False),
            (45, 102, False),
        ]:
            self.book.step(
                f"2026-12-28T14:{minute}:00Z",
                price,
                price + 0.01,
                {"technical": signal},
                available=f"2026-12-28T14:{minute}:12.783Z",
            )

    def test_availability_and_read_only_views(self):
        before = self.path.read_bytes()
        cutoff = "2026-12-28T14:40:12.782Z"
        prior = trade_events(self.root, cutoff, "technical")
        self.assertEqual([e["kind"] for e in prior], ["decision"])
        all_events = trade_events(self.root, strategy="technical")
        self.assertEqual(
            [e["kind"] for e in all_events], ["decision", "buy", "decision", "sell"]
        )
        self.assertEqual(len({e["id"] for e in all_events}), 4)
        self.assertIn("1 SPY", all_events[1]["detail"])
        bar = int(all_events[1]["time"]) - 12
        chart = prepare(
            dict(
                events=all_events,
                candles=[
                    dict(time=t, open=100, high=101, low=99, close=100)
                    for t in (bar, bar + 300)
                ],
            )
        )
        self.assertEqual(chart["events"][1]["anchor"], bar + 300)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(trade_events(self.root / "missing"), [])
        self.assertFalse((self.root / "missing").exists())

    def test_as_of_cost_and_position(self):
        partial = summarize(ledger(self.root, "2026-12-28T14:41Z"), "technical")
        basis = 101.01 * 1.0001 + 0.005
        self.assertAlmostEqual(partial["average_cost"], basis)
        self.assertAlmostEqual(partial["equity"], INITIAL + 101 - basis)
        self.assertEqual(partial["trades"], 0)
        complete = summarize(ledger(self.root), "technical")
        self.assertAlmostEqual(complete["daily"], 102 * 0.9999 - 0.005 - basis)
        self.assertEqual(complete["trades"], 1)
        self.assertEqual(complete["position"], 0)
        self.assertEqual(complete["win_rate"], 1)
        self.assertEqual(complete["costs"], self.book.summary()["technical"]["costs"])
        self.assertIsNone(complete["sharpe"])
        self.assertIsNone(complete["average_cost"])
