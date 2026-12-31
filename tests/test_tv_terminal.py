"""Offline end-to-end terminal contracts."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pandas as pd
from streamlit.testing.v1 import AppTest

from src import tv_signals as signals, tv_telemetry as telemetry
from src.tv_chart import prepare
from src.tv_terminal import preferences, market
from src.tv_analysis import add_sessions, build_payload
from src.tv_data import normalize
from tests.test_tv_validation import session, feed


class Terminal(unittest.TestCase):
    def test_live_marker_and_probability(self):
        f = session("2026-12-28 14:35", 6)
        payload = build_payload(f)
        add_sessions(payload, f, "5m")
        issued = f.index[0] + pd.Timedelta("0.9s")
        row = dict(
            forecast_id="one",
            scope="Daily",
            issued_at_utc=issued.isoformat(),
            probability_up=0.51,
            outcome=1,
            model_version="v1",
        )
        signals.add_forecasts(payload, [row])
        out = prepare(payload)
        self.assertEqual([e["kind"] for e in out["events"]], ["open", "neutral"])
        self.assertEqual(out["events"][1]["time"], issued.timestamp())
        self.assertEqual(out["events"][1]["anchor"], f.index[1].timestamp())
        dots = next(x["data"] for x in out["lines"] if x["name"] == "Up %")
        self.assertEqual(dots, [dict(time=f.index[1].timestamp(), value=51)])
        self.assertEqual(
            list(signals.filtered([row], 0.45, 0.55, ["neutral"], result="Correct")),
            [row],
        )
        self.assertEqual(
            list(signals.filtered([row], 0.45, 0.55, ["neutral"], result="Incorrect")),
            [],
        )

    def test_telemetry_is_fail_safe(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            with self.assertRaises(ValueError):
                with telemetry.cycle(root):
                    with telemetry.stage(2, "validation", 5):
                        raise ValueError("private")
            saved = next(root.glob("operations/cycles/*/*.json")).read_text()
            self.assertNotIn("private", saved)
            report = json.loads(saved)
            self.assertEqual(report["status"], "FAILED")
            self.assertEqual(telemetry.stage_table(report)[1]["status"], "FAILED")
            with patch.object(telemetry, "atomic_json", side_effect=OSError()):
                with telemetry.cycle(root) as record:
                    with telemetry.stage(9, "model", 1):
                        pass
            self.assertEqual(record["status"], "COMPLETED")

    def test_invalid_prices_and_calendar(self):
        rows = feed(session("2026-12-28 14:35", 1))
        rows[0]["values"]["high"] = 0
        with self.assertRaises(ValueError):
            normalize(rows, as_of="2026-12-29T00:00Z")
        state, t = market(pd.Timestamp("2026-12-24T18:00Z"))
        self.assertEqual(state, "Closed")
        self.assertEqual(t, pd.Timestamp("2026-12-28T14:35:10Z"))

    def test_dashboard_refresh_read_only(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            archive = root / "chart_archive"
            archive.mkdir()
            path = archive / "5m-fixture.json"
            path.write_text(json.dumps(dict(rows=feed(session("2026-12-28 14:35")))))
            code = f"from pathlib import Path\nfrom src.tv_terminal import navigation\nnavigation(Path({d!r}))"
            with patch(
                "src.tv_data.now", return_value=pd.Timestamp("2026-12-29T00:00Z")
            ):
                app = AppTest.from_string(code, default_timeout=20).run().run()
            self.assertFalse(app.exception)
            self.assertFalse(app.error)
            self.assertEqual(len(app.sidebar.radio[0].options), 14)
            self.assertEqual(len(app.get("component_instance")), 1)
            self.assertEqual(list(root.iterdir()), [archive])
            self.assertEqual(preferences(root)["timeframe"], "5m")
