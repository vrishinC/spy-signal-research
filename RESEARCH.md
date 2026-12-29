# Quantitative Market Direction Research

A configurable SPY research pipeline testing whether chart-pattern heuristics,
technical indicators and options information improve next-session direction
forecasts beyond price features. Predictions use completed-session inputs and
chronological validation. This is a portfolio research system, not a live trading
service. Bundled demo evaluations use fictional data with a planted relationship. A separate
first real SPY price study is recorded in reports/SPY_REAL_001.md.

## Run locally

Python 3.11+; the reviewed environment uses Python 3.13.5.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-lock.txt
python -m unittest discover -s tests -v
python -m src.train --demo --out runs/my_demo
streamlit run dashboard.py -- --run runs/my_demo
```

Use a fresh output directory for each experiment. `requirements-lock.txt` records
the verified environment; `requirements.txt` supplies broader compatible ranges.
The old `direction_model.py demo` and `fetch_alpha.py` commands remain supported;
see [legacy guide](reports/legacy_readme.md) for the original CSV collector.

## Real-data workflow

```bash
# Optional direct SDK/API-key probe; does not inspect Codex-managed OAuth:
python -m src.nexus_client --out reports/nexus_sdk_probe.json
# Optional handshake + schema discovery only; performs no MCP tool calls:
python -m src.nexus_client --remote

python -m src.train --config configs/config.yaml \
  --prices data/prices.csv --chain data/chain.csv --vix data/vix.csv \
  --out runs/spy_study_001
# Prices alone are supported by the modular pipeline:
python -m src.train --prices data/prices.csv --out runs/spy_baseline_001
```

Prices require `date,open,high,low,close,volume`. Supply all completed exchange
sessions and consistent adjustments across OHLC. Never mix adjusted closing
prices with unadjusted opens or option strikes. Chains require
`date,expiration,strike,type,bid,ask,volume,iv,delta`; IV is decimal, type is call/put.
Optional `gamma` and `transaction_count` unlock additional features. FRED VIX CSV
(`observation_date,VIXCLS`) or normalized `date,vix` is accepted; VIX is lagged one
underlying session. CSV prices and Parquet prices use the same validation.

Real-data training validates complete NYSE sessions within the supplied price span,
including holidays, special closures and early-close completion. Set inclusive
`price_start` and `price_end` in YAML to detect missing boundary sessions too.
Dates must be timezone-naive session labels, and unfinished sessions are rejected.
Real runs require an exchange calendar and default to `NYSE`; only `--demo` bypasses it.
The researcher must still verify source availability, corporate actions and snapshot
conventions before a real study. Calendar validation cannot authenticate vendor data.
Missing values
are retained for training-only imputation. Never combine synthetic prices with
real chains. Raw vendor data and credentials stay outside Git. The first real SPY price export is recorded separately with retrieval provenance.

See [data dictionary](reports/DATA_DICTIONARY.md) and
[research report](reports/RESEARCH_REPORT.md) for definitions and limitations.

## NexusTrade status

Codex-managed OAuth was renewed and verified on 2026-12-24. An authenticated
Codex app-server connection discovered 135 NexusTrade tools and successfully
exported 2,766 SPY sessions for 2015–2025 using `get_price_history`, which its schema
marks zero LLM cost. No API key or OAuth token was extracted into project code.

The current chat's native tool inventory may remain stale even after login. The
verified export used Codex's supported `mcpServer/tool/call` interface with an
ephemeral API context; no model turn or delegated agent was started. Sandboxed
`codex mcp list` can report Auth Unknown when it cannot access managed credentials,
while an authorized host invocation reports OAuth. A standalone requests client
without an API key still returning 401 does not test Codex-managed OAuth.

The first real price study is documented in
[SPY real study 001](reports/SPY_REAL_001.md). Its raw export and provenance live in
ignored `data/nexustrade/spy_2015_2025`; the fixed config is
`configs/spy_real_001.yaml`, and outputs are in `runs/spy_real_001`. The original
synthetic demonstrations remain unchanged.

`get_options_chain` exposes current chains and saved snapshots, not a historical
chain-date query. A subsequent authorized `screen_stocks` query verified historical
stored IV/delta in `lake.options_daily`. The matched-date IV/skew/term study is
recorded in [SPY_OPTIONS_MATCHED_001.md](reports/SPY_OPTIONS_MATCHED_001.md).
Its data contains a fixed reduced near-ATM/25-delta subset, not a full chain.
Four screener jobs were submitted for availability and export; these tools consume
LLM credits. No portfolio, agent, optimization, brokerage or trading action was used.
Historical Greek publication timing is unverified; one-session-lagged features
support retrospective research only, not certified point-in-time performance.

See [real-data readiness and verification](reports/REAL_DATA_READINESS.md) for the
calendar policy, options eligibility and simulation output changes.

## Research design

The default target is whether session t+1 closes above its open, using session t
features. Set `target: close_to_close` for a separate classification experiment;
that target deliberately disables the intraday strategy simulation. Configure
context CSV paths under `context` in YAML, e.g. `QQQ: data/qqq.csv`; missing symbols
are omitted and never replaced with fabricated data.

A–F compare price baseline, chart patterns, indicators, options, combined features,
and combined/regime/context features on identical eligible dates. Options groups
are omitted if no options/VIX input is supplied. Model families are regularized
logistic regression, a shallow random forest, XGBoost and LightGBM. Each has fixed,
conservative settings; algorithm choice uses four expanding development folds
and log loss. This small search avoids an unconstrained parameter sweep.

The most recent 20% of eligible labels form holdout. One observation is purged
at each temporal boundary. Imputation and scaling are fit within training folds.
Algorithms, feature groups and decision thresholds are written to
`frozen_specification.json` before holdout scoring. Thresholds maximize mean net
return across development out-of-fold predictions over a fixed candidate set.
Algorithms remain frozen during the holdout; weights refit every 21 observations
using earlier labels. The development-selected feature group is reported without
choosing a winner from holdout performance. Do not tune after reading holdout.

Exploration uses only development data: Pearson/point-biserial and Spearman
correlations, lagged and rolling correlations, mutual information, period splits,
conditional probabilities, approximate centered block-bootstrap p-values and
Benjamini–Hochberg adjustments. These are exploratory diagnostics, not proof of
persistent predictive power. Intervals for paired model log-loss differences use
21-observation moving blocks. Filtering missing data can make those blocks span
unequal calendar intervals.

Pattern pivots are confirmed after three bars. Heuristics use configurable
lookbacks and tolerances; no past feature row changes when future data arrives.
These definitions require empirical validation. Pattern-presence features describe
the current state and may persist; they are not a catalog of independently
verified textbook events. All inference remains observational.

## Outputs and dashboard

Each run saves validated prices and features in Parquet, a provenance manifest,
input fingerprints, configuration, frozen model specifications, development
statistics/correlations, holdout probabilities, metrics, model artifact, latest
research forecast, SHAP attribution, and underlying simulation CSVs.

The Streamlit dashboard shows annotated candles, support/resistance, patterns,
regimes, IV/options features, development correlations, holdout calibration,
model comparison, latest SHAP effects, probability history, equity and drawdown.
No live feed is implied. Model artifacts use joblib: load only trusted files.

Long/cash and long/short policies enter at the next open and exit at that close,
with proportional exposure of at most 1 and cash returning zero. New simulation CSVs
use execution-session dates and include every underlying session between the first
and last holdout execution dates. Missing-signal sessions explicitly hold cash.
Classification metrics still use only observed labeled predictions. Both sides pay
configured cost, slippage and commission assumptions. Each active day is a round
trip. SPY buy-and-hold includes overnight exposure, charges one entry/exit and
excludes cash distributions; its risk and dividend treatment differ. Its daily
returns and drawdowns include intervening sessions without predictions, and all
annualized simulation statistics count the complete evaluation session calendar.
The dashboard aligns new net simulation and net benchmark curves by execution date;
older artifacts retain their legacy rendering. No option
P&L, borrow fees, financing, taxes, impact or executable order fills are modeled.

## Project layout

- `src/data_loader.py`, `nexus_client.py`: validated storage and capability discovery
- `src/chart_patterns.py`, `technical_indicators.py`, `market_regimes.py`: causal features
- `src/options_features.py`, `feature_engineering.py`: chain aggregation and common dates
- `src/correlation_analysis.py`: development-only research diagnostics
- `src/train.py`, `evaluate.py`, `predict.py`, `explain.py`, `backtest.py`: research workflow
- `configs/config.yaml`: symbols, targets, costs, thresholds and feature settings
- `dashboard.py`: interactive experiment viewer
- `tests/`: alignment, causality, patterns, costs and evaluation checks
- `notebooks/exploratory_analysis.ipynb`: saved-run inspection

## Evidence-based resume description

Built a reproducible Python research pipeline comparing chart-pattern, technical
and options features using purged expanding-window validation, four classifier
families, probability calibration diagnostics, block-bootstrap uncertainty and an
interactive dashboard; validated engineering behavior on synthetic data.

Do not claim verified market accuracy, alpha, options profitability or production
readiness. Real-data validation and independent out-of-time replication remain
required.

## Matched price/options experiments

`configs/spy_options_matched_001.yaml` fixes a 2026 holdout and compares identical
price features with and without five lagged IV/skew/term features on the same rows.
`price_options_comparison: true` enables `G_price_options`;
`options_feature_columns` restricts inputs for reduced-chain exports;
`option_lag_sessions` shifts chain-derived features on the complete underlying
calendar before matching. `comparison_groups` can select study arms but must include
`A_baseline`. `holdout_start_date` overrides the fractional split with a fixed
feature-date boundary. These options default to the previous behavior when omitted.

The matched run saves the primary price-plus-options versus price paired log-loss
interval and a fixed-family logistic sensitivity comparison. Use
`runs/spy_options_matched_001/study_plan.json` and the report to review source
limitations before interpreting these historical results.

## Nested optimization experiment

The offline runner compares expanding/recent historical priors, tuned logistic
regression and shallow LightGBM on matched price-only and price-plus-options inputs.
Raw and cross-fitted sigmoid-calibrated variants are evaluated with nested purged
walk-forward validation. Every outer window freezes its choices from inner scores;
weights and calibrators update from earlier labels every 21 observations.

```bash
source .venv/bin/activate
python -m src.optimize --config configs/spy_optimization_001.yaml \
  --prices data/nexustrade/spy_options_prices_2021_2026/prices.csv \
  --chain data/nexustrade/spy_reduced_chain_2022_2026/chain.csv \
  --out runs/spy_optimization_002
streamlit run dashboard.py -- --run runs/spy_optimization_001
```

Use a fresh directory for each run. The completed first experiment is saved at
`runs/spy_optimization_001`; see [results](reports/SPY_OPTIMIZATION_001.md) and
[method](reports/OPTIMIZATION_METHOD.md). Full fit/label/prediction-date audits,
inner score histories, frozen outer choices, calibration coefficients and a final
fitted candidate for prospective testing are saved. The final candidate is chosen
by a separate full-history inner search, not the pooled outer ranking.

The existing historical outcomes have been inspected. Nested validation improves
chronological evaluation but does not make this a new untouched test. New data and
predictions logged after the final freeze are required for prospective evidence.
This optimization concerns probabilities; trading thresholds and P&L are not tuned.

## View forecasts on SPY candles

Open the dashboard with `runs/spy_optimization_001` as the Experiment directory.
The **SPY chart with model forecasts** section lets you select a model, adjust the
number of displayed sessions and set a forecast-confidence cutoff. Green up and red
down arrows are historical direction forecasts, aligned to their target session.
Hover for the preceding feature date, target date, probability and realized return.
The lower panel shows up probability for the charted session. The cutoff changes
the display only; it does not retrain the model or represent executed trades.
This historical chart uses saved prices. The live SPY section above refreshes
latest available prices and the frozen daily forecast separately.


## Live SPY updates

The optimization dashboard now includes **Live SPY and intraday forecast**.
Auto-refresh polls NexusTrade every 60 seconds while the page is active; use
**Refresh SPY now** for an immediate check. Choose **Daily candles + latest forecast**
to overlay the next-session direction marker. Quote and issuance timestamps are
shown, and cached or delayed data is identified.

The default **Intraday prices** view estimates the probability that SPY closes
above today's regular-session open. It uses the latest regular-session quote,
the first completed five-minute bar, and time to close. Refreshes use quotes
at most five minutes old. The intraday model was trained on 100 NexusTrade
sessions. Its walk-forward log loss across the last 25 sessions was 0.659
versus 0.733 for the expanding prior. Open the historical replay to see how the
estimate moved during a completed session.

In the **Daily candles + latest forecast** view, the frozen candidate for
`spy_optimization_001` is the historical prior, so its
53.7% up probability stays constant until an explicit refit. This model predicts
next-session open-to-close direction from completed daily inputs; it does not
predict intraday moves. See [live feed and forecast details](reports/LIVE_SPY.md)
for setup, audit logging, holiday handling and prospective-eligibility rules.

## OptionsSignal dual-provider dashboard

See [setup, verified coverage and research limits](MARKET_RESEARCH.md) for the six research pages, managed OAuth and prospective collection.
