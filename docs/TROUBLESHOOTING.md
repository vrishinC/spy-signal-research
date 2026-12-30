# Troubleshooting

| Symptom | Action |
| --- | --- |
| The dashboard shows older pages | Check the process working directory with lsof. The running copy may use another checkout. Stop that instance deliberately before switching the same port. |
| Daily issue missing | Compare the expected session with both last observed dates and inspect abstentions. Wait for a complete single-provider series. Never fill the gap with an intraday price. |
| Book warning | Inspect session attribution, timestamp, crossed levels and audit category. Preserve the original receipt locally. |
| Observer reports a duplicate | Check make status and the running job owner. Stop only the intended observer using make stop. |
| Worker idle after sleep | Check the last tick, collector snapshot and network. Restart one observer after confirming no active lock. Preserve missing decisions. |
| Experiment checksum mismatch | Restore a trusted matching artifact and source, or freeze a new version. Preserve earlier results. |
| Ledger fails reconciliation | Halt simulation, preserve the database and audit a separate copy. Never patch historical balances. |
| Provider unavailable | Check CLI discovery with the allowlist and provider authentication. Avoid printing login material. Continue offline analysis. |
| Font cache warning | Set MPLCONFIGDIR to a writable local cache for chart generation. The calendar package also emits NumPy timedelta deprecations on this lockfile. |
