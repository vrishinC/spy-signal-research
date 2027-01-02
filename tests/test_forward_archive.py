"""Worker timing, visual transitions and safety controls."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import pandas as pd
from src import forward_archive as archive
from src.forward_signals import transitions, equity, Config, KINDS
from src.forward_ui import annotate, decision_table
from src.tv_chart import prepare


class Research(unittest.TestCase):
    def test_decisions_require_matching_issue(self):
        t = pd.Timestamp("2027-01-04T14:40Z")
        row = dict(
            scope="Forward",
            horizon="15m",
            issued_at_utc=t,
            decision=dict(
                status="Research signal generated",
                signal="BUY_SPY",
                generated=True,
                reason="fixture",
            ),
        )
        for h, at in [("benchmark", t), ("30m", t), ("15m", t - pd.Timedelta("1s"))]:
            self.assertTrue(
                all(
                    d["Eligibility"] == "Unavailable"
                    for d in decision_table(row, h, at)
                )
            )
        table = decision_table(row, "15m", t)
        self.assertEqual(len(table), 12)
        self.assertEqual(table[0]["Signal"], "BUY SPY")
        self.assertEqual(table[-1]["Eligibility"], "Unavailable")

    def test_causal_transitions(self):
        times = pd.date_range("2027-01-04T14:35:00Z", periods=8, freq="5min")
        rows = [
            dict(forecast_id=str(i), issued_at_utc=t.isoformat(), probability_up=p)
            for i, (p, t) in enumerate(
                zip([0.6, 0.61, 0.541, 0.52, 0.43, 0.3, None, None], times)
            )
        ]
        rows[-1]["abstained"] = True
        result = transitions(rows)
        self.assertEqual(
            result,
            {
                "0": "bull",
                "3": "neutral",
                "4": "bear",
                "6": "unavailable",
                "7": "abstain",
            },
        )
        for i in range(len(rows)):
            self.assertEqual(
                transitions(rows[:i]), {k: v for k, v in result.items() if int(k) < i}
            )
        self.assertIn("1", transitions(rows, Config(persistence=2)))
        self.assertNotIn("3", transitions(rows, Config(cooldown=20)))
        self.assertEqual(
            transitions([rows[0], dict(rows[5], probability_up=0.6)])["5"], "bull"
        )

    def test_sides_and_maturity(self):
        r = dict(
            horizon="15m",
            price=100,
            probability_up=0.61,
            expected_return=0.003,
            trend_sign=1,
            rsi=60,
            macd=0.2,
            volume_ratio=1.2,
            vwap_gap=0.002,
        )
        self.assertEqual(equity(r)["signal"], "BUY_SPY")
        self.assertEqual(equity(r, 2, 100)["signal"], "HOLD")
        for p, signal in [(102, "TAKE_PROFIT"), (99, "STOP_LOSS")]:
            self.assertEqual(equity(dict(r, price=p), 2, 100)["signal"], signal)
        self.assertEqual(
            equity(dict(r, probability_up=0.3), 2, 100)["side"], "Sell to close"
        )
        self.assertEqual(equity(dict(r, probability_up=0.3))["signal"], "NO_TRADE")
        t = "2027-01-04T21:00:00Z"
        self.assertEqual(
            equity(dict(r, issued_at_utc=t, target_end_utc=t), 1, 100)["signal"],
            "CLOSE_POSITION",
        )
        self.assertFalse(
            equity(dict(r, horizon="remaining", entry_utc=t, target_end_utc=t))[
                "generated"
            ]
        )
        self.assertEqual(equity(dict(r, horizon="5m"))["signal"], "ABSTAIN")
        self.assertEqual(len(KINDS), 16)

    def test_capture_once_real_clock_guard_and_outcome(self):
        bar = pd.Timestamp("2027-01-04T15:05:00Z")
        issued = bar + pd.Timedelta(seconds=12)
        end = bar + pd.Timedelta(minutes=15)
        frame = pd.DataFrame(dict(close=[100.0], available=[bar]), index=[bar])
        decision = dict(
            bar_end=bar.isoformat(), issued_at_utc=issued.isoformat(), price=100.0
        )
        record = dict(
            decision,
            horizon="15m",
            target_end_utc=end.isoformat(),
            model_version="test",
            frozen_at_utc="2027-01-01T00:00Z",
            probability_up=0.61,
            expected_return=0.002,
        )
        with (
            TemporaryDirectory() as td,
            patch.object(archive, "now", return_value=issued),
            patch.object(archive, "bars", return_value=frame) as feed,
            patch("src.forward_features.build", return_value=pd.DataFrame()),
            patch("src.forward_models.predict", return_value=[record]),
        ):
            root = Path(td) / "data" / "market_research"
            folder = archive.artifacts(root)
            folder.mkdir(parents=True)
            model = folder / "models.json"
            model.write_text("{}")
            (folder / "seal.json").write_text(
                json.dumps(
                    dict(
                        sha256=archive.fingerprint(model),
                        sources={},
                        sealed_at=record["frozen_at_utc"],
                    )
                )
            )
            self.assertEqual(archive.capture(root, decision), "1 shadow records")
            self.assertEqual(archive.capture(root, decision), "Already recorded")
            self.assertEqual(archive.records(root, bar), [])
            self.assertIsNone(archive.records(root, issued)[0]["outcome"])
            feed.return_value = pd.DataFrame(
                dict(close=[101.0], available=[end]), index=[end]
            )
            result = archive.records(root, end)[0]
            self.assertEqual(result["outcome"], 1)
            self.assertEqual(len(result["options"]), 8)
            payload = dict(
                events=[],
                candles=[
                    dict(
                        time=int(bar.timestamp()),
                        open=100,
                        high=100,
                        low=100,
                        close=100,
                    )
                ],
            )
            flags = dict.fromkeys(
                [
                    "Technical signals",
                    "Historical outcomes",
                    "Ineligible opportunities",
                    "Options buys",
                    "Options sells",
                    "Option spreads",
                    "Equity signals",
                ],
                True,
            )
            annotate(
                payload, [result], False, flags, Config(), 0.45, 0.55, [result], True
            )
            for e in prepare(payload)["events"]:
                self.assertGreaterEqual(e["anchor"], e["time"])
            model.write_text("changed")
            self.assertIn("Unavailable", archive.observe(root, decision))
            self.assertFalse((root / "paper.sqlite").exists())
