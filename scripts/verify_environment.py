"""Check the isolated environment, portable prior and all project role definitions."""

from importlib.metadata import version
from pathlib import Path
import sys
import tomllib

from src.live import FrozenModel


def check():
    if sys.version_info[:2] != (3, 13) or sys.prefix == sys.base_prefix:
        raise RuntimeError("Use the project Python 3.13 virtual environment")
    locked = Path("requirements-lock.txt").read_text().splitlines()
    for line in locked:
        name, pin = line.split("==")
        if version(name) != pin:
            raise RuntimeError(f"Dependency mismatch for {name}")
    roles = list(Path(".codex/agents").glob("*.toml"))
    if len(roles) != 7:
        raise RuntimeError("Expected seven specialist configurations")
    for path in roles:
        role = tomllib.loads(path.read_text())
        if (
            role["name"] != path.stem
            or not role["description"]
            or not role["developer_instructions"]
        ):
            raise RuntimeError(f"Incomplete agent definition {path.stem}")
    prior = FrozenModel("runs/spy_optimization_001")
    if prior.bundle["specification"]["selected_arm"] != "prior":
        raise RuntimeError("Review local model override before using the prior")
    print(
        f"Checked {len(locked)} dependency pins, {len(roles)} role files and the daily prior"
    )


if __name__ == "__main__":
    check()
