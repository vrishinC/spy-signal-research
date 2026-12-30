"""Generate a local launchd job for the observer. Never register a second daily collector."""

import argparse
import os
from pathlib import Path
import plistlib
import shutil
import sys


def configuration(root, source, python, codex):
    logs = root / "data" / "market_research" / "operations"
    if (
        not (source / "latest.json").is_file()
        or not (root / "runs" / "shadow" / "selected.json").is_file()
    ):
        raise ValueError(
            "Require an existing collector snapshot and selected shadow version"
        )
    logs.mkdir(parents=True, exist_ok=True)
    return dict(
        Label="local.optionssignal.shadow",
        ProgramArguments=[
            python,
            "-u",
            "-m",
            "src.operations",
            "watch",
            "--source",
            str(source.resolve()),
        ],
        WorkingDirectory=str(root),
        EnvironmentVariables=dict(
            PATH=str(Path(codex).parent) + ":" + os.defpath,
            OMP_NUM_THREADS="1",
            OPENBLAS_NUM_THREADS="1",
            MPLCONFIGDIR=str(logs / "mpl"),
        ),
        RunAtLoad=True,
        KeepAlive={"SuccessfulExit": False},
        ThrottleInterval=300,
        Umask=0o077,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    codex = shutil.which("codex")
    if not codex:
        parser.error("Codex CLI missing")
    plistlib.dump(
        configuration(
            Path(__file__).resolve().parents[1], args.source, sys.executable, codex
        ),
        sys.stdout.buffer,
    )
