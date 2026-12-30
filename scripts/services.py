"""User launchd jobs for a standalone OptionsSignal installation on macOS."""

import argparse
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sqlite3
import tempfile

HOME = Path.home()
RUNTIME = HOME / "Library/Application Support/OptionsSignal"
AGENTS = HOME / "Library/LaunchAgents"
LABEL = "local.optionssignal."
JOBS = ("collector", "shadow", "dashboard")
DOMAIN = f"gui/{os.getuid()}"


def configuration(root, name, codex):
    logs = root / "logs"
    python = root / ".venv/bin/python"
    commands = {
        "collector": ["src.market_monitor", "--watch"],
        # One writer handles daily shadow, intraday inference and paper together.
        "shadow": ["src.operations", "paper"],
        "dashboard": [
            "streamlit",
            "run",
            "dashboard.py",
            "--server.address=localhost",
            "--server.port=8501",
            "--server.headless=true",
            "--server.fileWatcherType=none",
            "--browser.gatherUsageStats=false",
        ],
    }
    env = dict(
        PATH=str(Path(codex).parent) + ":" + os.defpath,
        MPLCONFIGDIR=str(root / "cache/matplotlib"),
        OPTIONSSIGNAL_MANAGED="1",
        OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
        PYTHONNOUSERSITE="1",
    )
    if name == "dashboard":
        experiments = sorted((root / "runs").glob("spy_optimization_*/metrics.json"))
        if experiments:
            env["OPTIONSSIGNAL_EXPERIMENT"] = str(experiments[-1].parent)
    return dict(
        Label=LABEL + name,
        ProgramArguments=[str(python), "-u", "-m", *commands[name]],
        WorkingDirectory=str(root),
        EnvironmentVariables=env,
        RunAtLoad=True,
        KeepAlive={"SuccessfulExit": False},
        ThrottleInterval=60,
        Umask=0o077,
        StandardErrorPath=str(logs / (name + ".err")),
        StandardOutPath=str(logs / (name + ".log")),
    )


def service(name):
    return DOMAIN + "/" + LABEL + name


def inspect_job(name):
    result = subprocess.run(
        ["launchctl", "print", service(name)], capture_output=True, text=True
    )
    if result.returncode:
        return {}
    return dict(
        line.strip().split(" = ", 1)
        for line in result.stdout.splitlines()
        if line.startswith(("\tpid = ", "\tworking directory = ", "\tstate = "))
    )


def install(name):
    """Install one plist only after its predecessor has been unloaded."""
    if inspect_job(name):
        raise SystemExit(f"Unload {name} before replacing its plist")
    if (
        not (RUNTIME / ".venv/bin/python").is_file()
        or not (RUNTIME / "runs/shadow/selected.json").is_file()
    ):
        raise SystemExit("Stage the reviewed application and its selected model first")
    codex = shutil.which("codex")
    if not codex:
        raise SystemExit("Codex CLI unavailable")
    job = configuration(RUNTIME, name, codex)
    (RUNTIME / "logs").mkdir(mode=0o700, exist_ok=True)
    AGENTS.mkdir(parents=True, exist_ok=True)
    path = AGENTS / (job["Label"] + ".plist")
    if path.is_symlink():
        raise SystemExit("Refusing symlinked job")
    if path.exists():
        previous = plistlib.loads(path.read_bytes())
        if previous == job:
            return
        if previous.get("Label") != job["Label"]:
            raise SystemExit("Conflicting job label")
        with tempfile.NamedTemporaryFile(
            dir=RUNTIME, prefix="original-" + name + "-", suffix=".plist", delete=False
        ) as f:
            f.write(path.read_bytes())
            print("Previous job backed up at", f.name)
    with tempfile.NamedTemporaryFile(dir=AGENTS, delete=False) as f:
        plistlib.dump(job, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def control(action, name):
    if action == "install":
        install(name)
        return
    if action == "start":
        path = AGENTS / (LABEL + name + ".plist")
        if plistlib.loads(path.read_bytes()).get("WorkingDirectory") != str(RUNTIME):
            raise SystemExit("Unexpected launchd job path")
        entry = inspect_job(name)
        if entry:
            if entry.get("working directory") == str(RUNTIME) and entry.get("pid"):
                print(name, "already running under launchd, PID", entry["pid"])
                return
            raise SystemExit("Already registered. Inspect status before restarting.")
        subprocess.run(["launchctl", "bootstrap", DOMAIN, str(path)], check=True)
        return
    entry = inspect_job(name)
    if entry.get("working directory") != str(RUNTIME):
        raise SystemExit("The managed job is not registered")
    if action == "stop":
        subprocess.run(["launchctl", "bootout", service(name)], check=True)
    elif action == "restart":
        subprocess.run(["launchctl", "kickstart", "-k", service(name)], check=True)


def evidence(data):
    """Show what was actually persisted, including abstentions and empty ledgers."""
    results = {}
    for folder, pattern in (("shadow", "*/*.json"), ("intraday", "*/*.json")):
        records = list((data / folder).glob(pattern))
        results[folder] = {
            "count": len(records),
            "latest": max(
                (
                    p.stem if folder == "shadow" else p.parent.name + "/" + p.stem
                    for p in records
                ),
                default=None,
            ),
        }
    ledger = data / "paper.sqlite"
    if ledger.is_file():
        connection = sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True)
        try:
            count, last = connection.execute(
                "SELECT count(*), max(at) FROM ticks"
            ).fetchone()
            results["paper_ticks"] = {"count": count, "latest": last}
        finally:
            connection.close()
    return results


def status():
    data = RUNTIME / "data/market_research"
    report = {"jobs": {n: inspect_job(n) for n in JOBS}}
    for name, file in [("collector", "collector.json"), ("shadow", "status.json")]:
        path = data / "operations" / file
        if path.exists():
            state = json.loads(path.read_text())
            state["pid_matches"] = str(state.get("pid")) == report["jobs"][name].get(
                "pid"
            )
            report[name] = state
    for name in ("power", "recovery"):
        path = data / "operations" / (name + ".json")
        if path.is_file():
            report[name] = json.loads(path.read_text())
    report["persisted"] = evidence(data)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=[
            "install",
            "start",
            "stop",
            "restart",
            "status",
            "report",
            "backup",
            "halt",
        ],
    )
    parser.add_argument("job", choices=JOBS, nargs="?")
    args = parser.parse_args()
    if args.action == "status":
        status()
    elif args.action in ("report", "backup", "halt"):
        subprocess.run(
            [
                str(RUNTIME / ".venv/bin/python"),
                "-m",
                "src.operations",
                args.action,
                "--source",
                str(RUNTIME / "data/market_research"),
            ],
            cwd=RUNTIME,
            check=True,
        )
    elif not args.job:
        parser.error("Choose a single job")
    else:
        control(args.action, args.job)
