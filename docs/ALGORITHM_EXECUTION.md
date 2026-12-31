# Algorithm execution

The collector publishes validated snapshots. The single locked shadow worker runs the scheduled model and paper gates. The display reads these outputs. Browser sessions never own the worker.

The daily freeze window starts 15 minutes before the NYSE open. The five-minute clock targets ten seconds after each completed bar from 09:35 ET to the penultimate bar. Early closes shorten the schedule. The countdown is an estimate based on the recent heartbeat and the exchange clock. Requests can finish later. Missed issues stay missing. The original proxy-fill guard still abstains after 120 seconds or on zero volume.

The worker records UTC timestamps and monotonic durations in private operations/cycles/YYYY-MM-DD JSON files. The chart has its own in-memory timing record. Open Execution details to select a run. A stage records its own source, observation count when defined, error class and elapsed milliseconds. A completed cycle can contain failed stages or handled errors. Journal I/O failure must not suppress a forecast. A stale RUNNING record after an interruption needs heartbeat verification.

Intraday runs read the price feed, validate the regular prefix, check eligibility, normalize price and remaining time, score the frozen logit, check risk, optionally update the ledger and publish once. Re-reading an existing slot skips those calls. Daily feature construction includes pattern evaluation. Daily regime labels are context. Separate chart calculations may use cached studies. No independent calibration stage exists for these models. Options and correlations are separate research views. Dashboard time ends at component dispatch. No browser paint or simulated timing is inserted into a worker record.

Read the [feature audit](../reports/MODEL_FEATURE_AUDIT.md) and [coverage report](../reports/FORECAST_RELIABILITY.md).
