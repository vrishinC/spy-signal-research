"""Bind a trained research bundle to reviewed code before shadow collection."""

import json
from pathlib import Path

from src.forward_archive import fingerprint, now, stamp
from src.forward_signals import HORIZONS

FILES = (
    "forward_features",
    "forward_models",
    "forward_signals",
    "forward_options",
    "forward_archive",
    "chart_patterns",
    "technical_indicators",
    "tv_data",
)


def seal(folder):
    path = folder / "models.json"
    d = json.loads(path.read_text())
    if set(d["models"]) != set(HORIZONS) or stamp(d["frozen_at_utc"]) > now():
        raise ValueError("Invalid research bundle")
    sources = {
        name + ".py": fingerprint(Path("src") / (name + ".py")) for name in FILES
    }
    for name in ("forward_features", "forward_models"):
        if sources[name + ".py"] != d["source_hashes"]["src." + name]:
            raise ValueError("Training source mismatch")
    with (folder / "seal.json").open("x") as stream:
        json.dump(
            dict(
                sha256=fingerprint(path), sources=sources, sealed_at=now().isoformat()
            ),
            stream,
        )


if __name__ == "__main__":
    seal(Path("runs/forward"))
