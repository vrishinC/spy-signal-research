# Live visualization

Open [OptionsSignal](http://localhost:8501/) and enable Chart workspace. The managed installation defaults to Live Algorithm. Its source directory is ~/Library/Application Support/OptionsSignal. In the managed checkout run `make dashboard` to check or start the existing launchd job. Use `make status` to see all jobs. Avoid running a second Streamlit process.

For a standalone checkout with the locked environment installed and port 8501 free, use `.venv/bin/python -m streamlit run dashboard.py --server.address localhost --server.port 8501` and enable Chart workspace. This command reads only the checkout's own archive. An empty installation remains empty.

The Streamlit fragment refreshes every 30 seconds in an active browser. The chart consumes local completed regular-session prices. The five-minute feed advances on validated receipts from the existing worker. Other timeframes reflect their own archive end times. The one-minute history is a fixed import. NexusTrade supplies daily and weekly prices. QQQ has limited reference coverage. No extended sessions have passed feed validation.

The chart reads immutable snapshots, archived market bars and first-received versions. Price studies reconstruct exchange bar closes. Live forecast and paper events use their actual issue and availability instants. The event anchor rounds forward to the first visible bar ending at or after that instant, or a separate time slot beyond the last bar. Hover or select to see the original time. Blank probability intervals are meaningful. The browser never requests model fitting, brokerage execution or a second collector.

Use the [chart integration notes](TRADINGVIEW_INTEGRATION.md), [algorithm journal](ALGORITHM_EXECUTION.md) and [replay guide](HISTORICAL_REPLAY.md) for details.
