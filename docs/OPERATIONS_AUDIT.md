# Operating OptionsSignal on macOS

## Start and inspect

Run commands from the repository with the Python 3.13 environment active. The managed checkout has a private .agent_state/managed.json pointer. The running application lives in `~/Library/Application Support/OptionsSignal`. Changes to a Git checkout do not deploy themselves.

```sh
source .venv/bin/activate
make status
python -m scripts.services start dashboard
python -m scripts.services start collector
python -m scripts.services start shadow
```

Start only missing roles. The service controller checks the registered directory and PID. The shadow job owns paper processing. Avoid a second watcher, manual tick or second Streamlit listener. LaunchAgents resume after user login. Keep the Mac powered, logged in, ventilated and open. The weekday wake and exchange-aware idle assertion cannot prevent lid sleep or recover missed forecasts. Check power events with `pmset -g sched` and the System Health timeline.

Open [the dashboard](http://localhost:8501/). Under **System Health**, verify nine model entries, the six-model seal, provider flags, outstanding labels and the evidence for each component. The model version is the forward parameter digest. The shared bundle hash appears above the inventory. **Live Algorithm** offers horizon and historical selection, layers and signal filters. Look for old issues and pending labels in the matrix. **Recorded Forecasts** selects the original daily and intraday versions. Use **Feature Intelligence** for a saved calculation, **Machine Learning Performance** for matched cohorts and **Research diagnostics** for reconstructed comparisons. **Paper Portfolio** and **Trade Journal** report simulations only. See [replay](FORWARD_REPLAY.md) and [options eligibility](FORWARD_OPTIONS.md).

## Collection and recovery

- The collector reads authorized NexusTrade and Robinhood market feeds after close. It records observations, retrieval times, quality checks, and prospective daily priors. A missing session can take repeated polls. Check latest.json, operations/collector.json and logs under the runtime. Never share authentication files.
- The worker watches the NYSE schedule. The daily candidate freezes during the last 15 minutes before open. Intraday attempts start after the first completed five-minute bar and stop before the close. Look at operations/status.json, worker.lock and bar_receipts. A retry uses the same slot. A completed slot is immutable. A stale input, incomplete prefix, failed seal or missed window warrants a gap. Never fabricate a late forecast.
- For a missing label, compare the provider, basis and receipt with the target. Intraday benchmark labels need the Robinhood daily equity bar. Forward outcomes are joined on read using mature five-minute bars. A receipt arriving later can settle a saved issue. It cannot create an earlier prediction.
- If a job is wedged, use `python -m scripts.services restart shadow` for the combined worker or replace the last argument with collector or dashboard. Recheck status, the two locks, the paper reconciliation and one listener. A failed reconciliation requires investigation before further simulation. Keep HALT and all existing risk checks intact. Never delete the lock or ledger to clear an error.

## Research and model changes

```sh
make check
make test
node --check src/tv_frontend/chart.js
python -m scripts.forward_train "$HOME/Library/Application Support/OptionsSignal/data/market_research" --out "runs/review-$(date +%Y%m%d-%H%M%S)"
```

The last command is an optional offline replication of the fixed December development study. It requires local historical receipts and a new output folder. Keep generated data private. Use `make train PRICES="/path/to/prices.csv"` for a daily candidate in the development registry and `make experiment` only with the matched archives described in the [validation protocol](VALIDATION_PROTOCOL.md). Training creates artifacts without authorizing a live selection. Compare target-aligned log loss, Brier score, calibration, coverage, block intervals and costed trades. Store the run ID, data hash, code, cutoff, parameters, scores and decision. Preserve older versions.

The managed benchmark requires the data-only prior. Generic future_model.joblib belongs to a separately specified and trusted optimization run. The shadow registry binds selected.json to an experiment and candidate hash. Review selection explicitly before changing it. Forward source changes require review and a fresh seal in a new bundle. Never overwrite an old seal. Freeze before eligible bars, collect prospectively, then require independent review and explicit approval before any promotion. A failed hash check warrants investigating installation drift. Do not automatically retrain or reseal.

## Rollback

The private January 1 snapshot is in `~/Library/Application Support/OptionsSignal-backup-20270101-giprsrmk`. It includes source, scripts, model and research folders, the task registry, root entry points, the lockfile and a SQLite online backup. It excludes the virtual environment and LaunchAgent installation. Use the same backup method before a future deployment.

1. Outside market hours, save current source and state. Compare each affected runtime source against the deployment being reversed. Preserve subsequent edits. Use the change list in the [verification report](../reports/OVERNIGHT_AUDIT.md).
2. Stop the three registered roles with `python -m scripts.services stop ROLE`. Restore only affected source files from the matching backup via temporary copies and atomic rename. Check file hashes. This deployment changed no model or data schema.
3. Start the registered roles as above. Recheck the dashboard, status, service locks and ledger. Never replace the current data directory, paper ledger, model registry or forecast journals with the overnight snapshot. Later receipts and settlements must survive rollback.
