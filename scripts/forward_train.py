"""Offline historical replication. Persist new artifacts once, never publish."""

import argparse
import hashlib
import json
from pathlib import Path
import pandas as pd

from src import forward_features, forward_models
from src.tv_data import bars
from src.providers.base_provider import now


def run(root, out):
    frame = bars(root, 5)
    frame = frame.loc[
        frame.index < pd.Timestamp(forward_models.HOLDOUT, tz="UTC")
    ].copy()
    if frame.empty or frame.available.max() > now():
        raise ValueError("No verified historical sample")
    factors = forward_features.build(frame)
    models, oos = forward_models.train(
        frame, factors, forward_features.GROUPS, forward_features.regime_table(factors)
    )
    if set(models) != set(forward_models.HORIZONS):
        raise ValueError("Incomplete model universe")
    scores, ablation, regimes = forward_models.summaries(oos)
    record = dict(
        models=models,
        frozen_at_utc=now().isoformat(),
        status=forward_models.STATUS,
        data_hash=hashlib.sha256(frame.to_csv().encode()).hexdigest(),
        latest_receipt=frame.available.max().isoformat(),
        source_hashes={
            m.__name__: hashlib.sha256(Path(m.__file__).read_bytes()).hexdigest()
            for m in [forward_features, forward_models]
        },
    )
    out.mkdir(parents=True, exist_ok=True)
    files = {"oos": oos, "metrics": scores, "ablations": ablation, "regimes": regimes}
    if (
        any((out / (name + ".csv")).exists() for name in files)
        or (out / "models.json").exists()
    ):
        raise FileExistsError("Archive exists. Select an unused output directory.")
    for name, data in files.items():
        data.to_csv(out / (name + ".csv"), mode="x", index=False)
    with (out / "models.json").open("x") as writer:
        json.dump(record, writer, allow_nan=False, sort_keys=True, indent=2)
    print(scores.to_string(index=False))
    print(record["frozen_at_utc"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--out", type=Path, default=Path("runs/forward"))
    args = parser.parse_args()
    run(args.root, args.out)
