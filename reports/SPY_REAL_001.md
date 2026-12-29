# First real SPY study: spy_real_001

A subsequent matched historical-options study is documented in [SPY_OPTIONS_MATCHED_001.md](SPY_OPTIONS_MATCHED_001.md); the results and original scope below are preserved.

## Result

The development-selected model did not beat the historical-prior probability baseline on the holdout. The frozen choice was A_baseline with XGBoost: 53.31% accuracy and 0.6948 log loss versus 54.41% accuracy and 0.6894 log loss for the expanding historical-prior classifier. No predictive edge was established in this first real-data run. No settings were changed after viewing holdout results.

## Data and authentication

Codex-managed NexusTrade OAuth login succeeded, host `codex mcp list` reported OAuth, and a managed app-server connection discovered 135 tools. The successful historical read used `get_price_history`, whose live schema marks it zero LLM cost. The ephemeral API context invoked no model turn and no delegated agent. No saved credentials were read or copied into project code.

Retrieved 2,766 SPY sessions at 2026-12-25T00:05:48.837556+00:00: 2015-01-02 through 2025-12-31. The requested inclusive bounds were 2015-01-01 through 2025-12-31. NYSE validation passed with no missing or extra sessions, and all sessions were complete. The tool labels its stock OHLCV split-adjusted and provides an as-traded close. Raw receipts, the original CSV and provenance are preserved under ignored `data/nexustrade/spy_2015_2025/`.

Source CSV SHA-256: `cd175de377d5a8acaa69619ccb02d170e4b47fdb3bee7c7af47927e289036e7f`.

The underlying upstream vendor and original-release vintages were not identified in the response. The prices are revised historical records, not an independently authenticated point-in-time archive. Calendar validation verifies date completeness, not source authenticity or publication timestamps.

## Frozen design

There were 2,716 eligible labeled feature rows after warm-up; 544 formed holdout. Development ended on feature date 2023-10-26; holdout feature dates began 2023-10-30. Execution dates cover 2023-10-31 through 2025-12-31, across 544 complete sessions.

Features use completed session t data; the label is whether session t+1 closes above its open. Four purged expanding development folds selected among the existing fixed logistic, random forest, XGBoost and LightGBM candidates. Development predictions selected the threshold; holdout model families and thresholds stayed frozen, with weights refit every 21 observations using earlier labels. A fixed plan and config hashes were saved before fitting; the selected specifications were saved before holdout scoring. This is an internal fixed-plan run, not an externally preregistered experiment.

No options, VIX or contextual-security inputs were used. F contains combined price/pattern/technical features and regimes, despite its legacy `F_regime_context` name. Historical options IV/delta chains remain unverified; the current-chain endpoint is not a historical chain export.

## Holdout classification

| Feature group | Development-selected model | Threshold | Accuracy | ROC-AUC | Log loss |
|---|---|---:|---:|---:|---:|
| A_baseline | xgboost | 0.60 | 53.31% | 0.4589 | 0.6948 |
| B_patterns | xgboost | 0.60 | 54.04% | 0.4974 | 0.6898 |
| C_technical | random_forest | 0.60 | 52.57% | 0.4819 | 0.6926 |
| F_regime_context | random_forest | 0.60 | 53.49% | 0.4829 | 0.6925 |
| Historical prior | expanding class frequency | n/a | 54.41% | 0.4471 | 0.6894 |

The historical-prior classifier predicted up on every holdout day; 296 of the 544 holdout targets were up. Accuracy above 50% alone therefore does not demonstrate useful forecasting. Pattern-only holdout log loss was lower than the development-selected group, but it was not promoted after observing the holdout. All reported group ROC-AUC values were below 0.50.

Selected-minus-prior log-loss difference: +0.005319; descriptive 95% paired moving-block interval [+0.000989, +0.010179]. Positive values favor the historical prior. The planned selected-versus-A_baseline comparison is identically zero because development selected A_baseline itself. All group comparisons are saved in `paired_uncertainty.json`; these diagnostics do not account for every source of research selection, revision or nonstationarity.

## Underlying simulations

Configured one-way costs are 2 bps plus 1 bp slippage, or 6 bps per intraday round trip. Cash earns zero. Every model had identical long/cash and long/short results here because none of its predictions crossed the frozen short-entry boundary. These are underlying SPY simulations, not options returns or actual fills.

| Policy | Active days / trades | Net cumulative return | Maximum drawdown |
|---|---:|---:|---:|
| A_baseline, long/cash | 3 | -0.21% | -0.99% |
| B_patterns, long/cash | 1 | 0.82% | 0.00% |
| C_technical, long/cash | 9 | 6.38% | -4.92% |
| F_regime_context, long/cash | 8 | 2.35% | -5.51% |
| Continuous SPY buy-and-hold | 1 entry/exit | 63.75% | -19.00% |

Buy-and-hold includes overnight exposure and excludes cash distributions. Intraday policies are flat overnight and were active on very few days, so returns are not exposure-matched. Sparse trades make win rates and Sharpe ratios especially unstable. Borrow, financing, taxes, market impact and executable fills are outside the simulation.

## Reproduce and review

```bash
source .venv/bin/activate
python -m src.train --config configs/spy_real_001.yaml \
  --prices data/nexustrade/spy_2015_2025/prices.csv --out runs/spy_real_002
streamlit run dashboard.py -- --run runs/spy_real_001
```

A rerun must use a fresh output directory. Keep the raw CSV and provenance fixed when testing reproducibility. `runs/spy_real_001` contains `study_plan.json`, `experiment.json`, `frozen_specification.json`, the model artifact, SHAP output, classification metrics, development-only diagnostics, holdout probabilities, and continuous execution-calendar simulations. The saved forecast is as of 2025-12-31; it is not a current or live signal.

The original synthetic runs are unchanged. The existing 43-test suite passed during pipeline readiness work; this real run independently passed input validation and completed training. No paid screener, NexusTrade research agent, portfolio, optimization, broker connection or order was created. Further hypothesis changes need a new study and an untouched evaluation period; this holdout has now been inspected.

Streamlit AppTest loaded this real run without exceptions. All exported strategy
calendars contain 544 sessions, and the saved position rows confirm no short entries.
