# Matched-date SPY options study: spy_options_matched_001

## Finding

This run did not establish a reliable incremental improvement from the selected options features. Price plus options had slightly lower holdout log loss (0.6972) than price alone (0.7002), but the paired difference was −0.002947 with a descriptive 95% interval [−0.014798, +0.007379], spanning zero. Adding options to a fixed logistic model slightly worsened log loss. Development selected A_baseline as the overall group. No model, feature, threshold or date changes were made after holdout scoring.

## Historical data found

Authenticated NexusTrade `screen_stocks` queries found historical stored IV, signed delta and gamma in `lake.options_daily`, alongside daily trade OHLCV, volume, transactions and session-boundary quote books. This is distinct from the current/saved-snapshot `get_options_chain` endpoint. The source audit also described `lake.options_quote_only_books`; that source lacks volume and Greeks and was not merged into this study.

The exported subset contains **9,646 contract observations across 1,206 sessions**, from 2022-03-07 through 2026-12-23. These are repeated daily observations, not 9,646 unique contracts or complete chains. No IV or Greeks were reconstructed, backfilled from current chains or synthesized.

The fixed selection requested an eligible universe of 7–90 calendar DTE, positive strike and bid, noncrossed ask, relative spread at most 50%, finite nonnegative volume, decimal IV in [.001, 5], and finite signed delta in [-1, 1] with calls nonnegative and puts nonpositive. For each session:

- Choose expiries nearest 10 DTE in [7, 21], 30 DTE in [20, 45], and 60 DTE in [45, 90]; ties use smaller DTE.
- Retain the call and put nearest the same-session SPY close at each expiry; strike ties use lower strike.
- At the chosen 30-day expiry, also retain contracts nearest +.25/−.25 delta within .15, with deterministic strike/ticker tie-breaking.
- Union and deduplicate the original source rows, yielding at most eight contracts per session.

The flat export was capped at 1,000 rows despite requesting 5,000; it was not treated as complete. Two daily-grouped pages returned 600 and 606 complete sessions. Declared global totals, page boundaries and final counts were verified. All first 1,000 flat observations matched the grouped export after call/put case normalization. Exact requests and raw responses are archived. The screener did not expose its generated SQL, so selection provenance consists of the vendor responses, recorded requests and local checks.

## Input audit and timing limits

- All 1,206 expected NYSE chain sessions are present, with no duplicate date/expiry/strike/type keys.
- Every OCC ticker agrees with SPY, expiration, option type and strike.
- All 9,646 rows pass the local shared eligibility filter.
- Every option-row underlying close matches the separately exported SPY history.
- Split-adjusted and as-traded SPY closes agree throughout the price input span. The option-source adjustment convention itself remains undocumented.
- The source audit describes final regular-session-minute NBBO at the actual exchange close. Historical Greek publication/as-of timestamps were not independently verified.

All options-derived features were lagged by one complete underlying session before matching. This is a timing precaution, not proof that historical Greeks were originally available in their present form. The run is **retrospective historical research**, not certified point-in-time or executable trading evidence. Vendor revisions and undocumented Greek timing remain material limitations.

## Frozen matched design

The underlying input contains 1,501 completed sessions from 2021-01-04 through 2026-12-23, including warm-up history. The study has **1,204 matched labeled rows**. Development ends on feature date 2025-12-30; one boundary observation is purged. Holdout feature dates begin on 2026-01-02, with **245 execution sessions from 2026-01-05 through 2026-12-23**. These target outcomes were outside the previously inspected `spy_real_001` period.

Both primary arms use identical eligible dates, targets, temporal folds and refit boundaries. The price-plus-options arm adds only these five one-session-lagged features to the same 11 price features:

| Feature | Definition |
|---|---|
| ATM IV near 30 DTE | Mean nearest-spot call/put IV at the expiry nearest 30 days within 20–45 DTE |
| 25-delta skew | Put IV minus call IV near −.25/+.25 delta, within .15 tolerance |
| IV term spread | ATM IV near 10 DTE minus ATM IV near 60 DTE |
| Five-session IV change | ATM IV difference across five underlying sessions |
| IV minus realized volatility | ATM IV minus annualized trailing 20-session close-return volatility |

Full-chain volume, delta/gamma activity, transaction-count aggregates, open interest, VIX, context securities and chart/technical features were excluded from the options addition. This does not test every kind of options information. Term spread is missing on 0.083% of matched feature rows and five-session IV change on 0.415%; the other selected features are complete. Permitted missing values use training-fold median imputation only.

Four purged expanding development folds chose among the existing fixed logistic, random forest, XGBoost and LightGBM candidates. Development predictions selected from thresholds .50/.55/.60. Families and thresholds were frozen before holdout scoring; model weights refit every 21 eligible observations using earlier labels. The fixed study plan and input/config hashes were saved before fitting.

The primary comparison evaluates the two development-selected pipelines. Because they selected different families, the main difference cannot be attributed solely to features. A prespecified fixed-logistic-family comparison addresses that concern.

## Holdout results

| Arm | Selected family | Accuracy | ROC-AUC | Log loss ↓ | Brier ↓ |
|---|---|---:|---:|---:|---:|
| Price only | Logistic | 49.80% | 0.4588 | 0.7002 | 0.2535 |
| Price + options | LightGBM | 52.65% | 0.4849 | 0.6972 | 0.2520 |
| Options only, secondary | XGBoost | 51.02% | 0.4229 | 0.7039 | 0.2553 |
| Historical prior | Expanding class frequency | 52.24% | 0.4252 | 0.6935 | 0.2501 |

Price plus options classified 129/245 directions correctly versus 122/245 for price alone. The historical-prior classifier was correct on 128/245 and had lower log loss than either primary pipeline. All feature-group ROC-AUC values were below .50. These results do not establish a directional forecasting edge.

| Prespecified paired log-loss difference | Mean | Descriptive 95% interval |
|---|---:|---|
| Price + options minus price, selected pipelines | −0.002947 | [−0.014798, +0.007379] |
| Logistic price + options minus logistic price | +0.001728 | [−0.001846, +0.007953] |

Negative differences favor options. Both intervals span zero. The fixed-family logistic models had log losses of 0.700186 without options and 0.701914 with options. Intervals use the existing paired 21-observation moving-block bootstrap with 2,000 draws. With only 245 holdout days there are relatively few independent blocks. These descriptive intervals do not correct for every researcher choice, revision or nonstationarity.

## Underlying simulations, secondary

All selected thresholds were .60. Each active day is a separate open-to-close round trip with 2 bps one-way cost plus 1 bp slippage, totaling 6 bps per round trip. Cash returns zero. No short boundary was reached, so long/cash and long/short results coincide.

| Policy | Active days / trades | Net cumulative return | Maximum drawdown |
|---|---:|---:|---:|
| Price only | 16 | +0.61% | −3.72% |
| Price + options | 22 | −6.50% | −7.61% |
| Options only | 5 | −5.58% | −5.58% |
| Continuous SPY buy-and-hold | 1 entry/exit | +6.91% | −11.62% |

These are SPY underlying simulations, not options-strategy returns or actual fills. Buy-and-hold retains overnight exposure and excludes cash distributions; intraday policies have different exposure. Sparse trades and simplified costs limit interpretation.

Four credit-consuming screener jobs were submitted for availability and export; exact charges were not returned. One oversized request was rejected before job submission. Price-history reads and status polling were marked zero LLM cost. No NexusTrade research agent, portfolio, paid backtest job, optimization, broker connection or order was created.

## Artifacts and verification

- `configs/spy_options_matched_001.yaml`: fixed configuration.
- `runs/spy_options_matched_001/study_plan.json`: inputs, hashes, scope, timing policy and holdout boundary recorded before fitting.
- `frozen_specification.json`: development-selected models and thresholds recorded before holdout scoring.
- `metrics.json` and `holdout_predictions.csv`: primary, options-only and fixed-family results on identical dates.
- `data/nexustrade/spy_reduced_chain_2022_2026/`: normalized subset, raw queries/responses, validation source and provenance.
- `data/nexustrade/spy_options_prices_2021_2026/`: independent underlying export and provenance.

The full **47-test suite** passed before this real run. New tests cover feature whitelisting, complete-calendar lagging across missing chain dates, fixed-date splitting and aligned predictions. The real run completed; matched predictions and all 245-session execution calendars were checked, and Streamlit AppTest loaded the run without exceptions. Prior synthetic and real-price runs were preserved.

```bash
source .venv/bin/activate
python -m src.train --config configs/spy_options_matched_001.yaml \
  --prices data/nexustrade/spy_options_prices_2021_2026/prices.csv \
  --chain data/nexustrade/spy_reduced_chain_2022_2026/chain.csv \
  --out runs/spy_options_matched_002
streamlit run dashboard.py -- --run runs/spy_options_matched_001
```

Use a fresh output directory and preserve raw source hashes. The 2026 holdout has now been inspected; changed hypotheses require a separate evaluation design, not tuning this holdout toward a favorable result.
