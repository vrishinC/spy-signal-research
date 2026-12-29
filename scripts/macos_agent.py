"""Print a launchd configuration for this checkout. No installation side effects."""
import os
import plistlib
import shutil
import sys
from pathlib import Path


def configuration(root, python, codex):
    logs = root / "data" / "market_research"
    return {
        "Label": "local.optionssignal.collector",
        "ProgramArguments": [python, "-u", "-m", "src.market_monitor", "--watch"],
        "WorkingDirectory": str(root),
        "EnvironmentVariables": {"PATH": str(Path(codex).parent) + ":" + os.defpath},
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 60,
        "Umask": 0o077,
        "StandardOutPath": str(logs / "collector.log"),
        "StandardErrorPath": str(logs / "collector.err"),
    }


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    codex = shutil.which("codex")
    if not codex:
        sys.exit("Codex CLI is required")
    plistlib.dump(configuration(root, sys.executable, codex), sys.stdout.buffer)
