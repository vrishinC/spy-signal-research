# OptionsSignal service verification

December 30, 2026 at 14:20 Eastern. See the [operator guide](../docs/DEPLOYMENT.md) for controls and recovery.

The upgraded [dashboard](http://localhost:8501) and both background workers are running under user launchd. Data collection, forecasting and local simulation ran automatically. The Mac slept during the session, interrupting coverage.

## Installation and recovery

The prior launchd job stalled during Python startup while opening its environment under Documents. The replacement uses a private, self-contained application directory under Application Support with an independent Python 3.13 environment. All 74 dependency pins matched. No macOS privacy or power settings changed.

The legacy daily collector, foreground observer and old dashboard were stopped before their respective replacements started. The earlier files and collector plist were preserved. The new deployment retained the market receipts, immutable forecasts, settlement records, selected model and abstentions. Research artifacts and operating data remain private.

One collector and one combined shadow and paper worker hold separate exclusive locks. One Streamlit listener owns 127.0.0.1 port 8501. All three jobs are configured for login startup and failure recovery. Targeted restarts produced new process IDs and fresh status files. The dashboard health endpoint returned OK. Browser checks covered Overview, System & Alerts and Paper Risk with the simulated journal.

## Observed results

| Check | Evidence |
| --- | --- |
| Automatic collection | The 05:09 ET snapshot contained 1,965 rows and 343 matches. Both daily SPY feeds included December 29. The observer consumed this snapshot on its next scheduled check. |
| Daily forecast | One experimental forecast saved at 09:23:41 ET, before the 09:30 open. Its input session closed before model registration, so it is excluded from the prospective evaluation. The static prior is unchanged. |
| Five-minute forecasts | By 14:20 ET there were 29 unique forecasts in 58 due intervals. System sleep and wake records coincide with gaps. No forecasts were backfilled. |
| Paper ledger | 15 distinct ticks and 14 abstentions accounted for all 29 saved forecasts. All six portfolios reconciled by replay, with eight simulated fills. No brokerage orders were placed. |
| Duplicate prevention | A restart within the 14:20 ET slot returned the same forecast. Forecast IDs and bar times were unique. SQLite tick times matched the set of accepted paper decisions exactly. Repeating the start commands left running jobs alone. |

The local alert inbox still flags missing intervals, unavailable or stale data and uncertain price-book quality. The heartbeat reflects the scheduler, while quote freshness depends on each source. The collector now rechecks UTC at most ten awake seconds apart while waiting. A sleeping or logged-out Mac cannot guarantee full coverage. The later reboot check is recorded below.

## Full reboot and login

On December 30, 2026, the Mac rebooted at 14:31:28 Eastern. The kernel boot session differed from the saved original. After login, all three LaunchAgents started automatically and the first recovery receipt passed all 12 checks at 14:42:34. The collector and combined worker held their exclusive locks and wrote fresh heartbeats with matching process IDs. The dashboard had one loopback listener and returned a healthy response. A Streamlit rendering test displayed the reboot confirmation and paper journal.

The 08:30 local weekday wake schedule persisted across reboot. One worker-owned idle-sleep assertion was active through 16:35 Eastern. The exchange calendar limits protection to one hour before open through 35 minutes after close. The morning wake itself still needs observation. The display can sleep normally.

The 14:35 interval was missed during the reboot and login gap. The 14:40 forecast was recorded at 14:42:34 and the paper engine abstained under the two-minute rule. No missed timestamp was backfilled. The 14:45 forecast and simulated ledger update completed automatically at 14:45:12 with the same service PIDs. All six portfolios reconciled, and all 33 forecast IDs and 18 ledger timestamps were unique. The post-reboot suite passed all 146 tests and `make check`.

## Independent checks

All 142 offline tests and `make check` passed. A separate replay of December 29 prices used synthetic receipt times in a temporary ledger. Polling every slot twice yielded 77 forecasts and 77 ticks with successful reconciliation. Those results do not enter the ongoing study.
