# Running OptionsSignal

## Managed macOS installation

Open [the local dashboard](http://localhost:8501) and use **Overview**, **System & Alerts** and **Paper Risk**. The app reads saved data. Closing the browser does not stop the jobs. On this Mac the private runtime lives under `~/Library/Application Support/OptionsSignal` and includes its own Python 3.13 environment, code, models, data and logs. The checkout and the earlier Downloads copy are separate. Do not start a worker from either copy.

| User LaunchAgent | Owns |
| --- | --- |
| local.optionssignal.collector | Post-close data, retries, static forecast and settlement |
| local.optionssignal.shadow | One scheduler for the experimental daily forecast, intraday decisions and local paper ledger |
| local.optionssignal.dashboard | Streamlit on localhost port 8501 |

Each job starts on user login and is configured for restart after an unsuccessful exit with a 60-second throttle. A user LaunchAgent needs a logged-in session. Keep the Mac awake with the lid open and network available for continuous coverage. Power settings are unchanged. After wake, the scheduler resumes with current data. Never recreate missed forecasts or simulated fills.

### Controls from the linked checkout

The private marker `.agent_state/managed.json` selects the managed Make targets. Check that `make status` lists three jobs, matching collector and shadow process IDs, a recent `at` for shadow, a current collector `next_check`, and a reconciled ledger. The status also reports persisted record counts and the latest timestamps. Counts have different meanings. A late bar can support a forecast while paper trading abstains.

| Command | Effect |
| --- | --- |
| `make status` | Inspect launchd, heartbeats, coverage and saved decisions |
| `make report` | Reconcile and summarize saved observations |
| `make backup` | Copy journals and take an integrity-checked SQLite backup under the runtime's runs/backups |
| `make halt` | Block new simulated entries and request exits on eligible future ticks. Review the ledger before clearing the runtime's data/market_research/HALT file |
| `make stop` | Unload only the combined worker for this login session. Positions remain recorded |
| `make paper` | Start the combined worker if unloaded |
| `make dashboard` | Start the dashboard if unloaded |

For individual jobs use `python3 -m scripts.services status` and `python3 -m scripts.services restart shadow`. Substitute `collector` or `dashboard` to control that role. Use `stop` to unload and `start` to bootstrap. Stopping does not remove the login plist. Repeated starts of a running managed job leave it in place. Manual collection, single ticks and a separate shadow worker are blocked in the linked checkout.

### Timing and recovery

The NYSE calendar controls decisions, short sessions and daylight saving time. Times below are Eastern. Saved timestamps are UTC.

- The daily shadow window starts at 09:15 and ends at the open. A saved issue is immutable. Eligibility for future evaluation is a separate check.
- The worker polls shortly after five-minute boundaries from 09:35 until just before the close. Only complete, validated bar sequences qualify. A delay over two minutes or zero volume prevents a paper tick. Fills use the next eligible tick with an assumed spread.
- The collector checks after close plus five minutes and retries pending inputs at 15-minute intervals. Outcome evaluation starts after 15 minutes and reports after 30. Later snapshots can refresh the report.
- Inspect `data/market_research/operations`, `alerts/inbox.json` under the market data directory, and `logs` under the runtime. Review data warnings separately from process health.

For upgrades, preserve the deployment and back up private data and the selected model. Stop writers before migrating state. Stage reviewed files and locked dependencies outside Documents and Downloads, verify checksums and reconcile SQLite. The command `python3 -m scripts.services install JOB` writes one user plist for a staged deployment and saves the prior plist if changed. Start one job at a time and verify status. To roll back, unload replacements before restoring the prior plist and code. Preserve new journals separately for reconciliation. Local source edits and model selection do not automatically change the running installation.

## Unlinked development checkout

Use `make test` or `make demo` offline. On a machine without an existing deployment, train and review a candidate with `make train PRICES=/path/to/prices.csv` and `make select ID=reviewed_identifier`. Use only one authorized daily collector. Choose either `make shadow SOURCE=/path/to/market_research` or `make paper SOURCE=/path/to/market_research` in the foreground. Use `make stop` in a second terminal. The linked installation already provides these functions.
