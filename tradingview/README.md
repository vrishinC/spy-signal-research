# OptionsSignal on TradingView

**Awaiting TradingView compilation verification.** These are standalone Pine Script v6 sources. No publication, active alert, TradingView deployment or external order connection was made.

Start with [installation and verification](../docs/PINE_SCRIPT_SETUP.md). Use ordinary AMEX:SPY candles and regular trading hours. Paste one file per editor tab.

| File | Role |
| --- | --- |
| [OptionsSignal_Indicator.pine](OptionsSignal_Indicator.pine) | Price overlays, completed-bar patterns, technical state and configurable research alerts |
| [OptionsSignal_Pane.pine](OptionsSignal_Pane.pine) | One selected lower study per copy, including RSI, MACD, volatility and volume |
| [OptionsSignal_Strategy.pine](OptionsSignal_Strategy.pine) | Isolated long-only 5-minute SPY simulation with costs and next-bar fills |
| [spy_intraday_forecast.pine](spy_intraday_forecast.pine) | Existing separate frozen intraday experiment, preserved unchanged |

The new scripts display technical calculations. Recorded Python forecasts, model eligibility, option chains, paper positions and evaluation remain in the local application. The legacy script uses a different target and updates its probability during an open bar. Its markers and the existing Python backtests in this directory belong to that separate experiment.

Offline regression checks from the repository root use `.venv/bin/python -m unittest discover -s tests -p 'test_tv_pine*.py'`. See the [verification procedure](../docs/PINE_SCRIPT_SETUP.md#verify-the-calculations) for the scope of the comparison.
