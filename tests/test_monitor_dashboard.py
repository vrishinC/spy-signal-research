"""Offline dashboard and alert behavior on synthetic local data."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from src.monitor_alerts import update
from src.providers.base_provider import now
from src.research_forecast import ROOT


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.snapshot = dict(
            retrieved=now().isoformat(),
            market="closed",
            expected="2026-12-29",
            rows=[
                dict(
                    provider="robinhood",
                    symbol="SPY",
                    kind="equity",
                    precision="session",
                    observed="2026-12-28T21:00:00Z",
                )
            ],
            providers={"robinhood": {"auth": "oAuth"}},
            requests=[],
            quality={"issues": []},
            attempts=[],
            simulation={"orders": [], "curve": []},
            performance={"n": 0},
        )

    def save(self, path, record):
        entry = self.root / path
        entry.parent.mkdir(parents=True, exist_ok=True)
        entry.write_text(json.dumps(record))

    def test_event_and_active_condition_deduplication(self):
        self.save("shadow/v1/day.json", dict(probability_up=0.51))
        self.save("shadow_outcomes/v1/day.json", dict(actual=1))
        self.snapshot["quality"]["issues"] = [
            dict(issue="unknown conventions", provider="robinhood", kind="book")
        ]
        self.snapshot["simulation"]["orders"] = [
            dict(mode="SIMULATED", symbol="SPY", time="t", side="SELL")
        ]
        first = update(self.root, self.snapshot, {"collector_failure": True})
        self.assertEqual(
            {x["category"] for x in first},
            {
                "collector_failure",
                "book_failure",
                "forecast",
                "evaluation",
                "simulated_trade",
            },
        )
        self.assertEqual(
            update(self.root, self.snapshot, {"collector_failure": True}), []
        )
        self.assertEqual(update(self.root, self.snapshot), [])
        again = update(self.root, self.snapshot, {"collector_failure": True})
        self.assertEqual([x["severity"] for x in again], ["critical"])

    def test_thresholds_disabled_types_and_invalid_probability(self):
        self.snapshot["simulation"].update(pnl=-20.0, curve=[dict(drawdown=-0.03)])
        self.snapshot["attempts"] = [dict(probability_up=2)]
        self.save(
            "alert_config.json", dict(disabled=["drawdown"], drawdown=0.02, loss=10)
        )
        found = update(self.root, self.snapshot)
        self.assertEqual({x["category"] for x in found}, {"loss", "validation_failure"})
        with self.assertRaises(ValueError):
            update(self.root, self.snapshot, config={"drawdown": -1})

    def test_paper_risk_views_and_alerts_read_without_writing(self):
        from src.paper import PaperBook

        path = self.root / "paper.sqlite"
        book = PaperBook(path)
        for t in ["14:35", "14:40"]:
            book.step(
                f"2026-12-29T{t}:00Z",
                100.0,
                100.01,
                {"prior": True},
                available=f"2026-12-29T{t}:01Z",
            )
        original = path.read_bytes()
        events = update(self.root, self.snapshot)
        self.assertTrue(any(e["category"] == "simulated_trade" for e in events))
        self.assertFalse(update(self.root, self.snapshot))
        with patch("src.research_dashboard.DATA", self.root):
            app = AppTest.from_file(
                str(ROOT / "dashboard.py"), default_timeout=15
            ).run()
            app.sidebar.radio[0].set_value("Paper Risk").run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.dataframe), 2)
        self.assertEqual(original, path.read_bytes())

    def test_old_recovery_receipt_cannot_claim_current_health(self):
        old = "2000-01-01T12:00:00Z"
        self.save(
            "operations/recovery.json", dict(at=old, healthy=True, reboot_verified=True)
        )
        self.save("operations/power.json", dict(at=old, until="2000-01-01T21:35:00Z"))
        with patch("src.research_dashboard.DATA", self.root):
            app = AppTest.from_file(
                str(ROOT / "dashboard.py"), default_timeout=15
            ).run()
            app.sidebar.radio[0].set_value("System & Alerts").run()
            self.assertFalse(app.exception)
            self.assertFalse(app.success)
            self.assertTrue(
                any("Service check is overdue" in w.value for w in app.warning)
            )
            self.assertTrue(
                any("protection status is overdue" in w.value for w in app.warning)
            )

    def test_empty_pages_and_malformed_snapshot(self):
        with (
            patch("src.research_dashboard.DATA", self.root),
            patch("src.monitor_dashboard.ROOT", self.root),
        ):
            app = AppTest.from_file(
                str(ROOT / "dashboard.py"), default_timeout=15
            ).run()
            for page in app.sidebar.radio[0].options:
                if page == "Experiments":
                    continue
                app.sidebar.radio[0].set_value(page).run()
                self.assertFalse(app.exception, page)
            (self.root / "latest.json").write_text("{")
            app.sidebar.radio[0].set_value("Overview").run()
            self.assertIn("unreadable", app.warning[0].value)

    def test_shadow_eligibility_and_legacy_views(self):
        self.save("latest.json", self.snapshot)
        self.save(
            "shadow/v/date.json",
            dict(
                issued_at_utc="2026-12-28T13:00:00Z",
                target_date="2026-12-28",
                model="Test model",
                forecast_id="v-date",
                experiment_id="v",
                probability_up=0.55,
                baseline_probability=0.52,
                prospective_eligible=False,
                contributions_log_odds={"feature": 0.02},
            ),
        )
        self.save(
            "shadow_outcomes/v/date.json", dict(forecast_id="v-date", eligible=True)
        )
        with patch("src.research_dashboard.DATA", self.root):
            app = AppTest.from_file(
                str(ROOT / "dashboard.py"), default_timeout=15
            ).run()
            self.assertFalse(app.exception)
            self.assertTrue(any("incomplete" in x.value for x in app.warning))
            self.assertEqual(app.metric[2].value, "0")
            app.sidebar.radio[0].set_value("Forecast Monitor").run()
            self.assertFalse(app.exception)
            self.assertEqual(app.metric[0].value, "55.00%")
            self.assertTrue(any("Excluded" in x.value for x in app.warning))
            app.sidebar.radio[0].set_value("Simulated Portfolio").run()
            self.assertFalse(app.exception)
            self.assertTrue(any("SIMULATED" in x.value for x in app.warning))
