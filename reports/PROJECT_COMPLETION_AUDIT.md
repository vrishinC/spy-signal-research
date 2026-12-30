# OptionsSignal completion audit

**PARTIALLY COMPLETED** as of December 29, 2026 ET. The integration branch adds a reproducible historical comparison, independent validation, shadow forecasting, a simulated ledger and monitoring. Historical validation found no reliable incremental advantage. The published prior remains in place. The forward study has zero eligible outcomes at review.

## Verified engineering results

- The clean starting revision efc9a67 passed 89 tests. The integrated suite passed 137 tests in 39.216 seconds using Python 3.13.5. The 48 additional checks cover causality, availability, timestamps, strike basis, provider handling, inference parity, model serialization, simulation accounting, restarts, monitoring and independent audit.
- The installed environment matched all 74 original lockfile entries. pip check, repository Ruff checks, formatting checks on four core modules and mypy on the registry passed. The synthetic demo completed with 240 holdout rows. Synthetic outcomes do not constitute market evidence. Calendar deprecation and font cache warnings remain.
- All seven specialist roles delivered handoffs. Three interrupted roles resumed. Authenticated read-only market-data checks succeeded. The [dataset manifest](DATASET_MANIFEST.md) identifies 20 research inputs. Candidate prediction and shadow artifact hashes matched their manifests.
- The [independent review](MODEL_VALIDATION_REPORT.md) covers archived and new scores, fresh intraday refits and a cash reconstruction across six simulated accounts. See [research conclusions](RESEARCH_RESULTS.md). No real transactions or remote publication occurred.

## Operational evidence

The following describes the December 29 audit. See [December 30 service verification](SERVICE_CUTOVER.md) for the subsequent launchd and dashboard changes.

The installed collector and Streamlit listener at port 8501 use the other installation. The new dashboard passed all 15 page render checks in Streamlit AppTest. It has not replaced that listener. The new worker mirrored a collector snapshot, recorded a missing-data abstention, produced alerts and a local report, and backed up the available forecast journal. A generated plist passed syntax validation, but launchd stalled while Python opened the environment. The new job was unloaded. The foreground observer acquired its lock, exited successfully on make stop and wrote a fresh heartbeat after restart. This verifies session operation only.

The selected shadow experiment `8bd47704fae044d9a12162bc51b17344` trained through December 23 on 1,451 complete training labels. It uses a fixed price, RSI, breakout and flag logistic specification distinct from the candidate benchmark comparison. A previous local fit remains preserved. The observer uses the original collector as its daily source. A snapshot at 00:52 UTC December 30 still lacked the December 29 SPY daily close from both providers. An intraday close cannot supply this input. Only feature sessions closing after registration can count toward the prospective assessment. The worker was started in shadow mode with simulated execution disabled. No candidate entered operational forecasting.

The worker reported approximately 207 MiB peak resident memory at one macOS check. This single process measurement excludes model training and other services. Data reuse, bounded provider retries and one-thread candidate fitting limit repeated work. No cost savings were measured and no paid service was added.

See the [traceability matrix](REQUIREMENT_TRACEABILITY.md), [agent execution](AGENT_EXECUTION_REPORT.md), [repository audit](REPOSITORY_AUDIT.md), [remaining work](REMAINING_WORK.md) and [operating guide](../docs/DEPLOYMENT.md).
