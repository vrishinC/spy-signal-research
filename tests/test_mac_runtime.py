"""Offline exchange calendar, power lifecycle and boot-change evidence."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd
import pandas_market_calendars as mcal

from src import mac_runtime as mac


class MacTests(unittest.TestCase):
    def test_sessions(self):
        calendar = mcal.get_calendar("NYSE")
        sessions = calendar.schedule("2026-03-05", "2026-12-28")
        for start, end in [
            ("2026-03-06T13:30Z", "2026-03-06T21:35Z"),
            ("2026-03-09T12:30Z", "2026-03-09T20:35Z"),
            ("2026-12-24T13:30Z", "2026-12-24T18:35Z"),
        ]:
            t = pd.Timestamp(start)
            self.assertIsNone(mac.awake_until(t - pd.Timedelta(seconds=1), sessions))
            self.assertEqual(mac.awake_until(t, sessions), pd.Timestamp(end))
            self.assertIsNone(mac.awake_until(pd.Timestamp(end), sessions))
        for day in ["2026-12-25", "2026-12-26"]:
            self.assertIsNone(mac.awake_until(pd.Timestamp(day + "T15:00Z"), sessions))

    def test_one_bounded_child(self):
        sessions = mcal.get_calendar("NYSE").schedule("2026-12-24", "2026-12-24")
        state = mac.ManagedMac(None)
        with patch.object(mac.subprocess, "Popen") as spawn:
            child = spawn.return_value
            child.poll.return_value = None
            t = pd.Timestamp("2026-12-24T18:34Z")
            state.power(t, sessions)
            state.power(t, sessions)
            spawn.assert_called_once()
            self.assertEqual(
                spawn.call_args.args[0][:5],
                ["/usr/bin/caffeinate", "-i", "-t", "60", "-w"],
            )
            child.poll.return_value = 1
            state.power(t, sessions)
            self.assertEqual(spawn.call_count, 2)
            child.poll.return_value = None
            state.power(pd.Timestamp("2026-12-24T18:35Z"), sessions)
            child.terminate.assert_called_once()
            self.assertIsNone(state.child)

    def test_real_boot_change_and_success_required(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(mac, "inspect_runtime") as inspect,
        ):
            root = Path(tmp)
            for boot, healthy, expected in [
                ("original", True, False),
                ("original", True, False),
                ("later", False, False),
                ("later", True, True),
            ]:
                obj = mac.ManagedMac(root)
                obj.power_ok = True
                obj.session = boot
                inspect.return_value = {"healthy": healthy}
                obj.audit()
                self.assertEqual(
                    json.loads((root / "recovery.json").read_text())["reboot_verified"],
                    expected,
                )
                self.assertEqual((root / "reboots/later.json").exists(), expected)

    def test_detect_overlapping_workers(self):
        ps = """22 1 /path/Python -m src.market_monitor --watch
23 1 /path/Python -u -m src.operations paper
24 1 /path/Python -m streamlit run dashboard.py
25 244 /old/Python -m src.operations watch --source other
26 244 /path/Python -m src.operations report
27 23 /usr/bin/caffeinate -i -w 23"""
        self.assertEqual(
            mac.process_inventory(ps),
            {
                "collector": [[22, 1]],
                "shadow": [[23, 1], [25, 244]],
                "dashboard": [[24, 1]],
            },
        )
