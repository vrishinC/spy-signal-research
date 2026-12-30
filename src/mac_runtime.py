"""Power management and restart evidence for the existing macOS worker."""

import http.client
import json
import math
import os
import re
import subprocess
import sys
import time
import uuid

import pandas as pd

from .live import atomic_json, schedule_around
from .providers.base_provider import now


def awake_until(t, schedule):
    for session in schedule.itertuples():
        start = session.market_open - pd.Timedelta(minutes=60)
        end = session.market_close + pd.Timedelta(minutes=35)
        if start <= t < end:
            return end
    return None


def output(*command):
    return subprocess.run(
        command, capture_output=True, text=True, timeout=6, check=True
    ).stdout


def boot_id():
    return str(
        uuid.UUID(output("/usr/sbin/sysctl", "-n", "kern.bootsessionuuid").strip())
    )


def process_inventory(text):
    """Retain only PIDs and parents. Never persist other processes' arguments."""
    found = {"collector": [], "shadow": [], "dashboard": []}
    for line in text.splitlines():
        parts = line.split(None, 2)
        if len(parts) != 3:
            continue
        pid, parent, command = parts
        if re.search(r"\s-m src\.market_monitor(?:\s|$)", command):
            role = "collector"
        elif re.search(r"\s-m src\.operations (?:watch|paper|once)(?:\s|$)", command):
            role = "shadow"
        elif re.search(
            r"(?:^|[/ ])streamlit run (?:\S*/)?dashboard\.py(?:\s|$)", command
        ):
            role = "dashboard"
        else:
            continue
        found[role].append([int(pid), int(parent)])
    return found


def inspect_runtime(control, assertion):
    from scripts.services import JOBS, RUNTIME, inspect_job

    jobs = {name: inspect_job(name) for name in JOBS}
    pids = {name: int(job.get("pid", 0)) for name, job in jobs.items()}
    inventory = process_inventory(output("/bin/ps", "-axo", "pid=,ppid=,command="))
    checks = {}
    for name, job in jobs.items():
        checks[name] = (
            job.get("state") == "running"
            and job.get("working directory") == str(RUNTIME)
            and inventory[name] == [[pids[name], 1]]
        )
    for name, status, lock, lifetime in (
        ("collector", "collector.json", control.parent / "collector.lock", 1200),
        ("shadow", "status.json", control / "worker.lock", 420),
    ):
        record = json.loads((control / status).read_text())
        age = (now() - pd.Timestamp(record["at"])).total_seconds()
        checks[name + "_heartbeat"] = (
            record.get("pid") == pids[name]
            and 0 <= age < lifetime
            and not record.get("error")
            and not record.get("errors")
        )
        checks[name + "_lock"] = output("/usr/sbin/lsof", "-t", str(lock)).split() == [
            str(pids[name])
        ]
        if name == "shadow":
            checks["paper"] = (
                record.get("paper") is True
                and record.get("paper_ledger") == "reconciled"
            )
            checks["shadow_model"] = bool(record.get("shadow_version"))
    checks["one_listener"] = output(
        "/usr/sbin/lsof", "-nP", "-t", "-iTCP:8501", "-sTCP:LISTEN"
    ).split() == [str(pids["dashboard"])]
    conn = http.client.HTTPConnection("127.0.0.1", 8501, timeout=4)
    try:
        conn.request("GET", "/_stcore/health")
        response = conn.getresponse()
        checks["dashboard_health"] = (
            response.status == 200 and response.read().strip() == b"ok"
        )
    finally:
        conn.close()
    if assertion:
        checks["idle_sleep_blocked"] = any(
            f"pid {assertion}(caffeinate)" in line
            and "PreventUserIdleSystemSleep" in line
            for line in output("/usr/bin/pmset", "-g", "assertions").splitlines()
        )
    return dict(
        pids=pids, processes=inventory, checks=checks, healthy=all(checks.values())
    )


class ManagedMac:
    """One bounded idle-sleep assertion per locked worker, no additional scheduler."""

    def __init__(self, control):
        self.control = control
        self.child = None
        self.until = None
        self.next_check = 0
        self.power_ok = False
        self.session = None

    def release(self):
        if self.child and self.child.poll() is None:
            self.child.terminate()
            self.child.wait(timeout=3)
        self.child = None
        self.until = None

    def power(self, t, schedule):
        end = awake_until(t, schedule)
        if self.child and (self.child.poll() is not None or self.until != end):
            self.release()
        if end is not None and not self.child:
            seconds = max(1, math.ceil((end - t).total_seconds()))
            self.child = subprocess.Popen(
                [
                    "/usr/bin/caffeinate",
                    "-i",
                    "-t",
                    str(seconds),
                    "-w",
                    str(os.getpid()),
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
            )
            self.until = end
        return dict(
            at=t.isoformat(),
            worker=os.getpid(),
            assertion_pid=self.child.pid if self.child else None,
            until=end.isoformat() if end is not None else None,
        )

    def prepare(self):
        self.power_ok = False
        try:
            t = now()
            state = self.power(t, schedule_around(t))
            self.power_ok = True
        except Exception as exc:
            state = dict(at=now().isoformat(), error=type(exc).__name__)
        atomic_json(self.control / "power.json", state)
        self.next_check = 0

    def audit(self):
        if time.monotonic() < self.next_check:
            return
        report = dict(at=now().isoformat(), healthy=False, reboot_verified=False)
        try:
            if not self.session:
                self.session = boot_id()
            baseline = self.control / "original_boot.json"
            if not baseline.exists():
                atomic_json(baseline, {"boot": self.session})
            original = json.loads(baseline.read_text())["boot"]
            report.update(boot=self.session, baseline_boot=original)
            if not self.power_ok or (self.child and self.child.poll() is not None):
                self.prepare()
                if not self.power_ok:
                    raise RuntimeError("power assertion unavailable")
            report.update(
                inspect_runtime(self.control, self.child.pid if self.child else None)
            )
            report["reboot_verified"] = report["healthy"] and self.session != original
            if report["reboot_verified"]:
                evidence = self.control / "reboots" / (self.session + ".json")
                if not evidence.exists():
                    atomic_json(evidence, report)
        except Exception as exc:
            report.update(
                healthy=False, reboot_verified=False, error=type(exc).__name__
            )
        atomic_json(self.control / "recovery.json", report)
        self.next_check = time.monotonic() + (300 if report["healthy"] else 15)


def managed_mac(control):
    if sys.platform == "darwin" and os.getenv("OPTIONSSIGNAL_MANAGED") == "1":
        return ManagedMac(control)
    return None
