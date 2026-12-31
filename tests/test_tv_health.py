"""Read-only system and agent monitoring with synthetic files."""

import json
import tempfile
import unittest
from pathlib import Path
import pandas as pd
from streamlit.testing.v1 import AppTest

from src.tv_health import components, agent_records


class HealthTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "data/market_research"
        self.t = pd.Timestamp("2025-01-02T21:15:00Z")
        self.root.mkdir(parents=True)

    def put(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))

    def test_inactive_services_are_unverified_and_do_not_create_files(self):
        rows = components(self.root, self.t)
        self.assertEqual(len(rows), 14)
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertTrue(all(r["Last success"] is None for r in rows))

    def test_time_and_partial_provider_status(self):
        t = self.t - pd.Timedelta("10min")
        self.put(
            self.root / "operations/status.json", dict(at=t.isoformat(), errors=[])
        )
        self.put(
            self.root / "latest.json",
            dict(
                retrieved=t.isoformat(),
                providers=dict(robinhood=dict(errors=["timeout secret_field"])),
                rows=[dict(provider="robinhood", retrieved=t.isoformat())],
            ),
        )
        self.put(
            self.root / "operations/cycles/day/01.json",
            dict(
                stages={
                    "ML inference": dict(
                        start=t.isoformat(),
                        end=t.isoformat(),
                        status="COMPLETED",
                        milliseconds=42,
                    )
                }
            ),
        )
        self.put(
            self.root / "operations/cycles/day/02.json",
            dict(
                stages={
                    "ML inference": dict(
                        start=self.t.isoformat(),
                        status="FAILED",
                        milliseconds=3,
                        error="hidden_field",
                    )
                }
            ),
        )
        rows = {r["Component"]: r for r in components(self.root, self.t)}
        self.assertEqual(rows["Robinhood MCP"]["Recorded state"], "Partial")
        self.assertEqual(rows["Scheduler"]["Recorded state"], "Heartbeat overdue")
        self.assertEqual(rows["ML inference"]["Last success"], t)
        self.assertEqual(rows["ML inference"]["Time (ms)"], 3)
        self.assertNotIn("secret_field", str(rows))
        self.assertNotIn("hidden_field", str(rows))

    def test_registry_activity_is_never_inferred(self):
        self.put(
            self.base / ".agent_state/tasks.json",
            [
                dict(
                    id="TV7",
                    agent="monitoring_engineer",
                    status="IN_PROGRESS",
                    last_updated=self.t.isoformat(),
                ),
                dict(id="../bad"),
            ],
        )
        (row,) = agent_records(self.root)
        self.assertEqual(row["Activity"], "—")
        self.assertEqual(row["Last execution"], "—")
        app = AppTest.from_string(
            f'from pathlib import Path;from src.tv_health import render_agents;render_agents(Path("{self.root}"))',
            default_timeout=15,
        ).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.metric[0].value, "1")
