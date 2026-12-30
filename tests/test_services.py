"""Offline verification for the combined launchd worker. All observations are fixtures."""

import json
from pathlib import Path
import tempfile
from unittest.mock import patch
import unittest

import pandas as pd
import pandas_market_calendars as mcal

from scripts import services
from scripts.services import configuration, JOBS
from src import market_monitor, operations, session_signals, shadow
from src.paper import PaperBook
from src.providers.base_provider import observation


class Services(unittest.TestCase):
    def test_one_process_per_role_and_shared_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            jobs = [configuration(root, n, "/path with spaces/codex") for n in JOBS]
            commands = [job["ProgramArguments"] for job in jobs]
            self.assertEqual(sum("src.operations" in c for c in commands), 1)
            self.assertEqual(sum("src.market_monitor" in c for c in commands), 1)
            self.assertIn("paper", commands[1])
            self.assertIn("--server.address=localhost", commands[2])
            with market_monitor.collector_lock(root):
                with (
                    self.assertRaises(RuntimeError),
                    market_monitor.collector_lock(root),
                ):
                    self.fail("concurrent collector entered")
            with market_monitor.collector_lock(root):
                self.assertTrue((root / "collector.lock").exists())

    def test_coverage_separates_abstention_and_missing_short_session_slots(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "intraday/2026-12-24"
            folder.mkdir(parents=True)
            (folder / "1435.json").write_text(
                '{"paper":"Abstained. Delayed or empty bar."}'
            )
            schedule = mcal.get_calendar("NYSE").schedule("2026-12-24", "2026-12-24")
            end = schedule.iloc[0].market_close
            counts = operations.session_coverage(end, schedule, root)
            self.assertEqual(counts["due"], 41)
            self.assertEqual(counts["forecasts"], 1)
            self.assertEqual(counts["paper_abstentions"], 1)
            self.assertEqual(counts["missed"], 40)

    def test_collector_rechecks_wall_clock_after_wake(self):
        t = pd.Timestamp("2026-12-29T21:00Z")
        with (
            patch.object(
                market_monitor, "now", side_effect=[t, t + pd.Timedelta("2h")]
            ),
            patch.object(market_monitor.time, "sleep") as sleep,
        ):
            market_monitor.wait_until(t + pd.Timedelta("15min"))
            sleep.assert_called_once_with(10)

    def test_start_does_not_duplicate_a_running_service(self):
        import plistlib

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            job = configuration(root, "shadow", "/bin/codex")
            (root / (job["Label"] + ".plist")).write_bytes(plistlib.dumps(job))
            running = {"working directory": str(root), "pid": "17"}
            with (
                patch.object(services, "RUNTIME", root),
                patch.object(services, "AGENTS", root),
                patch.object(services, "inspect_job", return_value=running),
                patch.object(services.subprocess, "run") as run,
            ):
                services.control("start", "shadow")
                run.assert_not_called()

    def test_provider_failures_are_sanitized_before_logging(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(session_signals, "Gateway") as gateway,
            patch.object(session_signals, "ProviderManager") as manager,
            patch.object(session_signals, "RobinhoodProvider"),
            patch.object(
                session_signals,
                "now",
                return_value=pd.Timestamp("2026-12-28T14:35:20Z"),
            ),
        ):
            session = (
                mcal.get_calendar("NYSE").schedule("2026-12-28", "2026-12-28").iloc[0]
            )
            manager.return_value.get.return_value = []
            for reason, expected in [
                ("OAuth required", "authorization required"),
                ("duplicate observation", "duplicate bar"),
                ("sensitive provider text", "unclassified feed failure"),
            ]:
                manager.return_value.audit = [{"error": reason}]
                with self.assertRaises(session_signals.IntradayFeedError) as caught:
                    session_signals.poll(session, paper=True, root=Path(tmp))
                self.assertEqual(str(caught.exception), expected)
            self.assertEqual(gateway.return_value.client.close.call_count, 3)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_scheduled_paper_ticks_and_frozen_daily_issuance_are_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            registry = root / "versions"
            registry.mkdir()
            (registry / "selected.json").write_text('{"experiment_id":"fixture"}')
            report = dict(
                snapshot="fixture",
                expected="2026-12-24",
                rows=[
                    dict(
                        kind="equity",
                        symbol="SPY",
                        precision="session",
                        provider="nexustrade",
                        observed="2026-12-24T18:00Z",
                    )
                ],
                providers={},
                quality={"issues": []},
            )
            (root / "latest.json").write_text(
                json.dumps(dict(report, retrieved="2026-12-24T18:15Z"))
            )
            issued = root / "shadow" / "fixture" / "2026-12-28.json"

            def freeze(*args, **kwargs):
                issued.parent.mkdir(parents=True)
                issued.write_text('{"forecast_id":"fixture"}')
                return json.loads(issued.read_text())

            with (
                patch.object(operations, "DATA", root),
                patch.object(operations, "CONTROL", root / "operations"),
                patch.object(shadow, "REGISTRY", registry),
                patch.object(shadow, "daily", side_effect=freeze) as daily,
                patch.object(operations, "summarize", return_value={}),
                patch.object(session_signals, "Gateway"),
                patch.object(session_signals, "ProviderManager") as manager,
                patch.object(session_signals, "RobinhoodProvider"),
            ):
                session = (
                    mcal.get_calendar("NYSE")
                    .schedule("2026-12-28", "2026-12-28")
                    .iloc[0]
                )
                bars = []
                for minute in [-16, -15, -10, 5, 10, 15, 20, 25]:
                    t = session.market_open + pd.Timedelta(minutes=minute, seconds=10)
                    if minute > 0:
                        price = 100 + minute / 10
                        bars.append(
                            observation(
                                "robinhood",
                                "equity",
                                "SPY",
                                t.floor("5min") - pd.Timedelta("5min"),
                                t,
                                "split adjusted",
                                "regular",
                                dict(
                                    open=100, high=110, low=99, close=price, volume=100
                                ),
                                precision="5minute start",
                            )
                        )
                        manager.return_value.get.return_value = bars
                    with (
                        patch.object(operations, "now", return_value=t),
                        patch.object(session_signals, "now", return_value=t),
                    ):
                        for _ in range(2):
                            status = operations.tick(root, paper=True)
                            self.assertFalse(status["errors"])
                            self.assertEqual(status["shadow_frozen"], minute >= -15)
                self.assertEqual(daily.call_count, 1)
                self.assertEqual(manager.return_value.get.call_count, 5)
                self.assertEqual(len(list((root / "intraday").glob("*/*.json"))), 5)
                book = PaperBook(root / "paper.sqlite", readonly=True)
                self.assertTrue(book.reconcile())
                self.assertEqual(len(book.curve()), 30)
                evidence = services.evidence(root)
                self.assertEqual(evidence["shadow"]["count"], 1)
                self.assertEqual(evidence["intraday"]["count"], 5)
                self.assertEqual(evidence["paper_ticks"]["count"], 5)
                self.assertTrue(any(x["status"] == "filled" for x in book.journal()))
