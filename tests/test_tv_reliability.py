"""Synthetic exchange slots. No platform services or production storage."""

import json
from pathlib import Path
import tempfile
import unittest

from src.tv_reliability import timeline


class ReliabilityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.day = "2025-11-28"
        self.record = dict(
            issued_at_utc=self.day + "T14:38:01Z",
            cutoff=self.day + "T14:38:00Z",
            bar_end=self.day + "T14:35:00Z",
            target_date=self.day,
            probability_up=0.49,
            forecast_id="sample",
            paper="Abstained. Delayed or empty bar.",
        )

    def save(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))

    def test_holiday_half_day_dst_and_cutoff(self):
        self.assertEqual(timeline(self.root, "2025-11-27"), [])
        slots = timeline(self.root, self.day, as_of=self.day + "T14:39:59Z")
        self.assertEqual(len(slots), 41)
        self.assertFalse(any(r["due"] for r in slots))
        self.assertEqual(slots[-1]["slot_et"], "12:55")
        self.assertEqual(len(timeline(self.root, "2025-06-02")), 77)
        self.assertIn("13:35:00", timeline(self.root, "2025-06-02")[0]["slot_utc"])

    def test_missing_and_duplicate_ticks(self):
        self.save(
            "operations/power_events/" + self.day + ".json",
            [
                dict(
                    start=self.day + "T14:34:00Z",
                    end=self.day + "T14:39:30Z",
                    cause="Computer sleep",
                )
            ],
        )
        event = dict(
            at=self.day + "T14:40:10Z", tasks=["intraday"], errors=["no observations"]
        )
        (self.root / "operations/events.log").write_text(
            (json.dumps(event) + "\n") * 2 + "bad\n"
        )
        rows = timeline(self.root, self.day)
        self.assertEqual(rows[0]["cause"], "Computer sleep")
        self.assertFalse(rows[0]["processed"])
        self.assertEqual(rows[1]["cause"], "Missing market data")
        self.assertEqual(rows[1]["ticks"], 2)
        self.assertEqual(sum(r["processed"] for r in rows), 1)
        self.assertEqual(rows[2]["cause"], "Unknown")

    def test_abstention_is_separate(self):
        self.save("intraday/" + self.day + "/1435.json", self.record)
        self.save(
            "bar_receipts/" + self.day + "/1435.json",
            dict(rows=[dict(values=dict(volume=100))]),
        )
        self.assertEqual(
            timeline(self.root, self.day, as_of=self.day + "T14:37:30Z")[0]["forecast"],
            "Pending",
        )
        row = timeline(self.root, self.day)[0]
        self.assertEqual(row["forecast"], "Saved")
        self.assertEqual(row["paper"], "Abstained · delayed")
        self.assertTrue(row["processed"])
        self.assertTrue(row["paper_abstained"])

    def test_invalid_timestamp(self):
        self.save(
            "intraday/" + self.day + "/1435.json",
            dict(self.record, issued_at_utc=self.day + "T14:40:00Z"),
        )
        row = timeline(self.root, self.day)[0]
        self.assertEqual(row["forecast"], "Invalid")
        self.assertEqual(row["cause"], "Timestamp inconsistency")
