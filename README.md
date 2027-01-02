# OptionsSignal · SPY research

Can options activity, price patterns and other markets improve a daily SPY direction forecast beyond an expanding historical probability? This Python research system tests that question on matched sessions. It also keeps a separate prospective forecast journal, a 14-page chart workspace plus a legacy research interface, six local simulated portfolios and the original TradingView study.

**The historical evidence does not establish a predictive or trading advantage.** In 630 matched sessions per target, the expanding prior scored 0.69182 log loss for next open to close. A calibrated combined model scored 0.69277. For close to close the candidate scored 0.68852 versus 0.68978, with a paired 95% interval spanning zero. No daily comparison passed Holm correction. The published 53.74% daily probability is a fixed historical frequency.

The separate intraday model reproduced 75.05% accuracy across only 25 validation sessions. Carrying forward the sign of the price move since the open scored 83.02%. A separate model for the remaining move scored 39.34%. See the [independent review](reports/MODEL_VALIDATION_REPORT.md), [daily results](reports/MODEL_COMPARISON.md), [pattern study](reports/CHART_PATTERN_RESEARCH.md), [options study](reports/OPTIONS_RESEARCH.md), [correlations](reports/CORRELATION_RESEARCH.md) and [paper replay](reports/PAPER_TRADING_REPORT.md).

```mermaid
flowchart LR
  MCP[Read-only market data] --> R[Timestamped receipts]
  R --> Q[Calendar and quality checks]
  A[Licensed archives] --> Q
  Q --> F[Shared feature functions]
  F --> H[Historical walk-forward studies]
  F --> S[Frozen shadow model]
  Q --> P[Static prior]
  Q --> I[Completed five-minute bars]
  I --> T[Intraday forecasts]
  I --> B[Local paper ledger]
  S --> J[First issuances and outcomes]
  T --> J
  P --> J
  J --> V[Independent scoring]
  H --> V
  B --> V
  V --> D[Streamlit and reports]
  R --> D
```

The pipeline uses pandas, NumPy, scikit-learn, LightGBM, XGBoost, Plotly, Streamlit and SQLite. Provider adapters limit requests to market data. Exchange calendars, confirmed pivots, as-traded strike comparisons and purged walk-forward folds govern the studies. The [research protocol](docs/RESEARCH_PROTOCOL.md) and [validation rules](docs/VALIDATION_PROTOCOL.md) separate the four targets. Future work requires recorded publication times, richer standard-contract histories and at least 252 prospective sessions before promotion review. All trading is simulated. This is research software, with no brokerage execution.

Start with [installation](docs/INSTALLATION.md), [architecture](docs/ARCHITECTURE.md), [daily operations](docs/DEPLOYMENT.md) or the [completion audit](reports/PROJECT_COMPLETION_AUDIT.md). See [limitations](docs/KNOWN_LIMITATIONS.md) before interpreting the results.

For the managed Mac, [open the dashboard](http://localhost:8501) and run `make status` from the linked checkout. See [deployment verification](reports/SERVICE_CUTOVER.md) for observed coverage and limits.

## Forward forecasts and strategy replay

Select **Prediction horizon** above the SPY chart to inspect saved 5, 15, 30 or 60-minute forecasts, the remaining session or the next regular session. The close-versus-open benchmark cannot trigger forward trades. A missing issue leaves the strategy matrix unavailable. An active issue indicates timing only and does not establish a predictive advantage.

The matrix beside the chart shows equity and options decisions with rejection reasons. Expand **Forecast details** for the selected issue. Use **Layers** to toggle forecasts, indicators, patterns and equity or options signals. **Simulated executions** selects a separate paper portfolio. The chart gives probabilities a taller pane and skips pattern labels when no clear space remains.

In **Historical Replay**, choose **Forward study** and **Reconstructed walk-forward**. Enable **Simulate position decisions** to evaluate an open SPY lot on later forecasts. A sale uses the next completed mark or scheduled maturity, whichever comes first. The default replay retains fixed exits. Reconstructed decisions never enter the paper ledger. Option screens require verified contracts and adequate simulated collateral.

## Managed Mac installation

Open [OptionsSignal](http://localhost:8501/) and start with **System Health**. Run `make status` in the managed checkout. The separate LaunchAgents run a collector, a combined shadow and paper worker, and the localhost dashboard. Use the [operating guide](docs/OPERATIONS_AUDIT.md) before starting services or training a candidate. Running a second standalone watcher would create an independent archive.

The 53.74% fixed benchmark, daily shadow model, intraday close-versus-open benchmark and six forward candidates have distinct identities and targets. No model has execution approval. The [verification report](reports/OVERNIGHT_AUDIT.md) lists model identities, limitations, architecture, test evidence and the prospective checklist.

## Start with synthetic data

Use Python 3.13 on macOS or Linux. The demo and tests run without provider credentials.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-lock.txt
python -m unittest discover -s tests
python -m src.train --demo --out runs/quant_demo_v2
streamlit run dashboard.py --server.address localhost -- --run runs/quant_demo_v2
```

Choose **Experiments** to inspect the synthetic run. The other pages show market observations, options, research forecasts, prediction history, simulated performance and data quality. They start empty until the collector runs.

## Collect market data on an unmanaged checkout

With Codex CLI installed, authenticate each provider using your own authorized account. Review provider permissions and fees before collecting data. The application limits tool calls to market data. Access depends on each provider and account.

```sh
python -m src.providers.base_provider nexustrade
python -m src.providers.base_provider robinhood
python -m src.market_monitor --watch
```

The collector checks after each NYSE close and retries missing data every 15 minutes. The published daily model is a constant historical prior selected by nested walk-forward validation. The daily simulation uses one share above 50% and records fills after the completed session. The intraday indicator below uses a separate price-responsive model.

See the [collector and alerts guide](MARKET_RESEARCH.md), [research workflow](RESEARCH.md), [matched options study](reports/SPY_OPTIONS_MATCHED_001.md), and [optimization results](reports/SPY_OPTIMIZATION_001.md). Historical study paths refer to locally generated artifacts. Raw provider data, personal forecasts, simulation histories, credentials, and local service registrations are excluded. Regenerate historical experiments with your own licensed inputs. Only load trusted local joblib files.

## TradingView indicator

This repository contains a TradingView indicator and two prospective simulations using the frozen 65% BUY and 35% SELL thresholds. The indicator estimates the probability that SPY closes above its regular-session open. It uses the first completed five-minute bar, the current SPY price and the time left in the session.

Open `AMEX:SPY` on a standard five-minute chart and paste [the indicator](tradingview/spy_intraday_forecast.pine) into TradingView’s Pine Editor. The BUY and SELL labels require a confirmed candle. Optional SELL CALL and SELL PUT markers show exits for the indicator’s simulated positions. The published model retains the original coefficients and validation summary, with vendor replay bars removed.

## December 28, 2026 results

This was one session after the model’s December 24 training cutoff. All signal-driven simulated fills used the next five-minute candle’s recorded open as the price reference. Any remaining position exited at the final regular-session candle’s open.

| Simulation | Trades | Gross P&L | Net P&L |
| --- | ---: | ---: | ---: |
| SPY shares | 1 | −$0.4200 per share | −$0.5777 per share |
| SPY options | 2 | −$160.00 | −$170.60 |

The shares simulation charged one basis point of adverse slippage and $0.005 per share per fill. The options simulation used one contract per position and charged $2 of adverse slippage and a $0.65 fee per fill. It mapped BUY to a long call and SELL to a long put, with December 30 expiration and the nearest whole-dollar strike at the signal candle’s close. The put lost $166.30 net and the call lost $4.30 net. This is a single-session result.

## Run the five-minute backtests

Install the project dependencies with `python -m pip install -r requirements.txt`. The shares runner needs `curl`.

```sh
python tradingview/run_spy_holdout.py --date 2026-12-28 \
  --model models/spy_intraday_model.json --output results/2026-12-28
python tradingview/backtest_spy_options.py \
  --spy-ohlc results/2026-12-28/spy_5m_ohlc.csv \
  --model models/spy_intraday_model.json \
  --option-dir results/2026-12-28/options_ohlc \
  --output results/2026-12-28/options_backtest.json
```

The shares runner requests five-minute candles from Yahoo Finance, subject to the provider's intraday history window. For the options run, supply one actual OHLC CSV per required OCC symbol. The December 28 run used `SPY261230P00735000` and `SPY261230C00738000`. Files use `time,open,high,low,close`, with timezone-aware candle-start timestamps. The runner reports missing opens instead of calculating incomplete P&L. Raw vendor files are excluded from this repository.
