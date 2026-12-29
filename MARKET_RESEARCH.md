# OptionsSignal market research

## Run locally

From the repository root, activate the existing environment. Codex CLI must be on PATH. Use only trusted local model artifacts and run Streamlit on loopback.

```sh
source .venv/bin/activate
python -m src.market_monitor --settle-minutes 5
streamlit run dashboard.py --server.address localhost -- --run runs/quant_demo_v2
```

The sidebar offers six research pages alongside Experiments. Refresh collects a new snapshot, attempts a prospective forecast and updates completed outcomes and simulations. To run continuously in a foreground terminal, use `python -m src.market_monitor --watch --settle-minutes 5`. It checks after scheduled NYSE closes including early closes, retrying every 15 minutes until first issuance or the next open. Stop with Ctrl+C. The watcher retries outstanding outcomes and simulation inputs independently every 15 minutes. The cutoff is the actual data freeze after collection, at or after the configured delay. Late data never gets backdated. Run a separate refresh during market hours for live chain analysis.

If OAuth expires, run these from the same environment, complete the provider's consent screen and rerun collection.

```sh
python -m src.providers.base_provider nexustrade
python -m src.providers.base_provider robinhood
```

## Verified permissions and coverage

On December 28, 2026 Codex reported OAuth for both official URLs. The app restricts server startup and dispatch, validates discovered argument schemas, and rejects unrecognized actions. Robinhood advertised an internal OAuth scope. No provider-level guarantee of read-only scope was established. The guard is local to this application. Credentials remain with Codex. No private financial records are queried. No execution tools are registered by the app.

- https://nexustrade.io/api/mcp returned get_price_history, get_intraday_prices and get_options_chain including saved_snapshot reads. Daily stock OHLCV is split adjusted. History also supplied unadjusted_close. Sampled last prices have no verified adjustment basis. Option history is daily, with trade and book fields when present. Modeled marks and placeholder 1970 timestamps are excluded from executable books.
- https://agent.robinhood.com/mcp/trading returned get_equity_historicals, get_equity_quotes, get_equity_fundamentals, get_equity_price_book, get_equity_technical_indicators, get_index_historicals, get_index_quotes, get_option_chains, get_option_instruments, get_option_quotes and get_option_historicals. Verification covers only tested requests and dates. The code requests split-adjusted regular equity bars, filters interpolated rows, and separates last trades, book updates and index venue times. Five-minute option OHLC does not establish trade sizes, fills, historical Greeks or IV. The option bar adjustment basis is unknown. Availability is conservatively the first receipt in the collection, never inferred from a historical timestamp. Daily session labels map to scheduled equity closes. Five-minute timestamps are UTC interval starts. Quote timestamps included fractions up to nanoseconds, which do not establish feed latency. A contractual delay and maximum history are unknown.

## Reconciliation evidence

The December 28 verification run compared 330 SPY sessions, nine QQQ sessions and one RSI-14 pair. All matched SPY closes agreed. Twelve SPY opens differed. One discrepancy exceeded rounding precision. No differences changed the open-to-close labels. The comparison preserves source values separately. Neither synchronized IV nor cross-provider spread agreement was established.

A 120-second TTL applies to quotes. Sampled strikes are within two dollars of rounded spot. Robinhood expirations are nearest to 1, 2, 30 and 60 calendar days among dates after today. The sampled ATM strike is nearest to spot. Skew is median lower-strike put IV minus median higher-strike call IV within the sample. These estimates require recent two-sided quotes with nearby spot timestamps. No current chain inputs enter past records.

## Research rules

The primary daily feed is NexusTrade. A separately complete Robinhood series may be used when the first fails. Eligible series must contain at least 100 consecutive exchange sessions through the expected session. The collector uses the bundled models/spy_daily_prior.json unless a trusted local runs/spy_optimization_001/future_model.joblib is present. It selected the historical prior, with no feature effects. Context includes confirmed patterns, market regimes, indicators and eligible option and volatility observations. These do not modify the model. Eligibility ends before the target open. Accuracy uses 0.5 and open-to-close direction. Calibration includes Brier score, probability bins, cumulative and trailing 20-session accuracy. Observed outcomes come from the issuance provider.

Local data/market_research holds snapshots, forecasts, outcomes, simulation_inputs and a replaceable latest.json view. Publication is first-write-wins using atomic links. Files are not tamper-proof against local filesystem access. Preserve this directory. No vendor snapshots belong in Git.

The independent local SIMULATED ledger starts with $10,000, buys one SPY share above 50% probability, and sells at the same day's close. Completed Robinhood daily bars only, 1 bp slippage and $0.005 fee each side. The gross benchmark holds one share intraday on each covered day. Drawdown uses end-of-day equity. Missing sessions remain pending. There is no brokerage paper account, intraday position management or order submission.

Run `python -m unittest discover -s tests` for the local suite. The provider tests use mocks and temporary files. Successful mocked issuance and accounting do not establish forward performance.

## Background collection and alerts

The foreground watcher works without installing a service. For macOS login startup, stop any foreground watcher first. From the activated environment, generate the launch agent locally. Use a new label if another checkout already uses this name.

```sh
mkdir -p data/market_research ~/Library/LaunchAgents
agent=~/Library/LaunchAgents/local.optionssignal.collector.plist
test ! -e "$agent" && python scripts/macos_agent.py > "$agent" && launchctl bootstrap "gui/$(id -u)" "$agent"
```

To stop the installed agent, run `launchctl bootout "gui/$(id -u)/local.optionssignal.collector"`. Move the generated plist out of LaunchAgents to prevent startup at login.

After the first successful collection, run `python scripts/spy_alerts.py --initialize` once to mark existing events as seen. Poll `python scripts/spy_alerts.py` for a JSON object mapping new event IDs to messages. After your notification client delivers a message, run `python scripts/spy_alerts.py --ack EVENT_ID` with the returned ID. Entry and exit events may arrive together. The repository includes the event reader. Notification delivery and scheduling are personal integrations configured separately.

## Historical study utilities

The optional `python -m scripts.export_spy` and `python -m scripts.export_prices` commands request bounded historical samples via a separately configured NexusTrade CLI connection. The query templates in scripts/queries document historical requests that may incur provider charges. The validation script expects original-format responses under data/chain_exports and checks the original study's fixed row counts. Run `python -m scripts.validate_chain` only in a fresh study checkout. It writes local study data and regenerates the matched configuration.
