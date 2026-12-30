# Running OptionsSignal

| Mode | Entry point | State |
| --- | --- | --- |
| Development | make test or make demo | Temporary fixtures or fresh runs directory |
| Historical research | make experiment and make backtest | New candidate ID or dedicated replay folder |
| Shadow | make shadow | Selected candidate and immutable decisions, no ledger ticks |
| Paper | make paper | Same observation loop plus separate SQLite paper ledger |

Use one daily collector. Check the existing job on macOS with `launchctl print "gui/$(id -u)/local.optionssignal.collector"` and confirm its working directory. The observer consumes the directory containing latest.json. With the existing installation, use the following commands from this checkout.

```sh
export SOURCE="$HOME/Downloads/options-direction-ml/data/market_research"
make status
make report SOURCE="$SOURCE"
make shadow SOURCE="$SOURCE"
```

The final command stays in the foreground. Start only when the worker is stopped. On a new machine the observer needs a candidate. Run `make train PRICES=/path/to/prices.csv`, review the printed experiment, then `make select ID=the_printed_identifier`. Selection only affects the shadow worker. Use an existing authorized daily collector or the original `python -m src.market_monitor --watch` from the activated environment. Avoid overlapping a manual collection with a scheduled run.

From a second terminal, run `make stop` and check `make status`. For candle-based simulation use `make paper SOURCE="$SOURCE"` after stopping shadow. Run `make halt` to block new paper entries and request exits on later eligible ticks. Review the ledger before clearing the HALT file. Stopping a worker never fabricates a liquidation. Use `make backup` for dated copies of journals and an integrity-checked SQLite backup under runs/backups. Back up runs/shadow and market receipts separately. To recover, stop the worker, preserve the original directory, restore into a separate working copy, verify checksums and reconcile the ledger before switching.

The NYSE calendar drives ET decisions, including short sessions and DST. A poll follows each five-minute boundary by about ten seconds. Health checks use the local snapshot, with the morning phase starting at 08:30 ET. A daily issue is attempted from 09:15 until the open. A manual once also tries a pre-open issue. Intraday decisions run from 09:35 until the last eligible completed bar. No backdated forecasts after downtime. The collector handles close plus five minutes and its original 15-minute retries. The observer evaluates available outcomes after 15 minutes and creates a report after 30 minutes, refreshing on a new snapshot. Weekly and monthly snapshots record drift, recent standardized input means when available, experiment counts and risk diagnostics. Model review, parameter studies and new fits remain explicit. Look at alerts/inbox.json and operations/status.json each day. Health at a recorded instant cannot guarantee the next poll.

A local launchd plist generator is provided in scripts/shadow_agent.py. An attempted registration in this environment stalled before Python finished startup and was unloaded. Use the verified foreground command. There is no verified login persistence. Sleep, network loss, CLI sign-in and operating system directory access can interrupt observation. For an always-on alternative use one private host with the same lockfile, a dedicated unprivileged user, an encrypted persistent volume, approved provider authentication and a single supervisor with bounded recovery. Monitor missing sessions and backup integrity. No hosting was provisioned.
