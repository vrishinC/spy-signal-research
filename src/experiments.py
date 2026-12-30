"""Append-only research metadata and explicit selection of an experimental artifact."""

from __future__ import annotations

import hashlib
import json
import subprocess
import uuid
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

from .live import atomic_json

ROOT = Path(__file__).resolve().parents[1]
STATES = (
    "EXPERIMENTAL",
    "VALIDATED",
    "SHADOW",
    "PAPER_TRADING",
    "REJECTED",
    "ARCHIVED",
)


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def manifest(paths: dict[str, Path]) -> dict:
    sources = {
        name: {"name": path.name, "sha256": digest(path), "bytes": path.stat().st_size}
        for name, path in sorted(paths.items())
    }
    key = hashlib.sha256(json.dumps(sources, sort_keys=True).encode()).hexdigest()
    return dict(dataset_id=key, sources=sources)


def environment() -> dict:
    files = [*ROOT.glob("*.py"), *(ROOT / "src").rglob("*.py")]
    versions = {
        versioned.split("==")[0]: version(versioned.split("==")[0])
        for versioned in (ROOT / "requirements-lock.txt").read_text().splitlines()
        if "==" in versioned
    }
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True
    )
    return dict(
        commit=commit.stdout.strip() or None,
        dependencies=versions,
        source_checksums={str(p.relative_to(ROOT)): digest(p) for p in files},
    )


def register(root: Path, sources: dict[str, Path], artifact: Path, **metadata) -> Path:
    run_id = uuid.uuid4().hex
    directory = root / run_id
    directory.mkdir(parents=True, exist_ok=False)
    record = dict(
        experiment_id=run_id,
        executed_at=datetime.now(UTC).isoformat(),
        **environment(),
        **manifest(sources),
        **metadata,
        artifact=artifact.name,
        artifact_sha256=digest(artifact),
    )
    atomic_json(directory / "experiment.json", record)
    return directory
