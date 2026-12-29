# OptionsSignal | Daily Direction Forecasting

A reproducible quantitative-finance ML project investigating a specific question:

**Do end-of-day options-market features improve out-of-sample forecasts of the next regular trading session's SPY direction, compared with conventional price features alone?**

This is research and a portfolio project. It does not forecast individual option prices, execute trades, or establish a profitable strategy. Synthetic demonstration metrics are not evidence of market performance.

## 1. Quick start (works without a market-data subscription)

Requires Python 3.11+ and the packages in `requirements.txt`.

```bash
python -m venv .venv
source .venv/bin/activate       # macOS/Linux
# .venv\\Scripts\\activate     # Windows PowerShell: .venv\\Scripts\\Activate.ps1
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python direction_model.py demo --out runs/demo
```

The demo generates 1,250 fictional weekday observations and fictional options snapshots. A weak feature/return relationship is deliberately planted to exercise the pipeline. Demo weekdays are not a market calendar. Do not cite demo metrics as investment or research results.

Outputs:
- `metrics.json`: selected algorithms, development CV log loss, holdout accuracy, balanced accuracy, ROC-AUC, Brier score, log loss, underlying-proxy statistics, and latest available probability.
- `holdout_predictions.csv`: date-aligned out-of-sample predictions and illustrative proxy returns.
- `evaluation.png`: performance comparison and proxy equity curves.
- `model.joblib`: final fitted research model and ordered feature list. Never load an untrusted pickle/joblib file.

## 2. Data and target definition

One observation per completed trading session **t**, after the required data is available and before the next regular session opens. Only point-in-time data are eligible. Pick SPY first; do not mix SPY, SPX, and unrelated options chains. SPY has liquid listed options, but contract spreads and missing quotations still matter.

Target:
```
r[t+1] = close[t+1] / open[t+1] - 1
y[t] = 1 if r[t+1] > 0 else 0
```

A zero return is coded as non-up. A signal formed after the close of t predicts the **next session's open-to-close underlying return**, not close-to-close and not the price of a call or put. This avoids pretending a signal derived from close-t data could have entered at that same close. The label is built from the underlying calendar before joining options data. Supply a complete price calendar and only completed sessions: missing price days would incorrectly change the horizon.

Suggested real sample: 2015–2025 or another continuous multi-year period with validated timestamps. Use chronological development/test partitions; the code reserves the last 20% as holdout. If suitable data are available, test across distinct volatility regimes. Keep a data manifest listing symbol, dates, vendor, retrieval timestamps, snapshot time, fields, and licensing.

### Dataset options

| Dataset | What to collect | Access / limitations |
|---|---|---|
| Underlying SPY daily OHLCV | Date, open, high, low, close, volume | Export from broker/market-data provider; use a consistent price adjustment basis and complete trading calendar |
| FRED VIXCLS | Daily VIX close | Publicly accessible daily index; code lags by one session to accommodate publication; not SPY-specific IV |
| Cboe historical options volume | SPY daily call/put volume, if available for chosen period | Historical volume download; distinguish exchange-specific products and coverage; no full chain/Greeks |
| Cboe DataShop Option EOD Summary | SPY option series, quotes, volume, and optional IV/Greeks | Commercial dataset; historical coverage from January 2012; analytics add-on at 15:45 ET |
| Alpha Vantage Historical Options | Per-symbol, per-day option chain, IV, delta, quotes and volume | Premium API, available history since 2008; rate limits and subscription apply |

Start with price + VIX as a low-cost **options-derived volatility proxy**. This is not the same as a full-chain project. For the strongest resume project, add actual point-in-time SPY option-chain snapshots from a licensed provider. Do not use today's chain to infer old historical chains, and never publish vendor raw data without rights.

Sources:
- Cboe VIX history: https://www.cboe.com/tradable_products/vix/vix_historical_data
- FRED VIXCLS: https://fred.stlouisfed.org/series/VIXCLS
- Cboe historical options data: https://www.cboe.com/us/options/market_statistics/historical_data/
- Cboe Option EOD Summary: https://datashop.cboe.com/option-eod-summary
- Alpha Vantage historical options documentation: https://www.alphavantage.co/documentation/#historical-options

### Input format

CSV columns are case-insensitive. Use ISO calendar dates (YYYY-MM-DD), one underlying, one consistently timed snapshot per option series per day, and decimals for IV and delta. Convert percentages (e.g. 23% -> 0.23). Export date fields in the exchange's session date. When using 15:45 Greeks and closing underlying prices, record the timing difference; for a more precise study, use contemporaneous underlying quotes for moneyness. Update the adapter if necessary.

**data/prices.csv**
```csv
date,open,high,low,close,volume
2024-01-02,472.16,473.45,470.01,471.65,30000000
```
Above is a schematic row, not verified real data.

**data/chain.csv**
```csv
date,expiration,strike,type,bid,ask,volume,iv,delta
2024-01-02,2024-02-02,470,call,8.10,8.20,1900,0.22,0.54
2024-01-02,2024-02-02,470,put,6.15,6.25,1550,0.23,-0.46
```
Schematic rows only. Supply the entire eligible chain (not just two series). Filter source data to SPY; the script expects one underlying. Open interest is deliberately excluded because its publication timing varies.

**data/vix.csv**: FRED export with `observation_date,VIXCLS` or normalized `date,vix`. Missing values are permitted. Do not forward-fill.

Real-data mode:

```bash
# Baseline using options-derived VIX only
python direction_model.py train --prices data/prices.csv --vix data/vix.csv --out runs/vix

# Full options market study
python direction_model.py train --prices data/prices.csv --chain data/chain.csv --vix data/vix.csv --out runs/full
```

The user-supplied inputs are marked unverified until the researcher validates provenance, session completeness and timing. Real-data adapters and vendor requests have not been executed in this environment.

## 3. Architecture and features

```
Historical OHLCV + Historical options snapshots + VIX
                         |
             Validate / join by session date
                         |
           Causal rolling & cross-sectional features
                         |
       Build next-session direction and return labels
                         |
       Expanding CV (1-session purge) -> select model
                         |
       Frozen holdout specification -> walk-forward refit
                         |
       Compare prior vs OHLCV vs OHLCV + options
                         |
           Metrics, predictions, chart, fitted model
```

Price-only features: 1/5/20-day returns, same-session return, overnight gap, intraday range, 10/20-day realized volatility, distance to 10/50-day moving averages, relative volume.

Options features:
- Log put/call volume ratio: liquid series, 20–60 calendar days to expiration (DTE), +1 pseudocount. These are total volumes, not necessarily signed buying or selling.
- ATM IV: average call/put IV at strikes nearest spot, nearest expiration to 30 days within 20–45 DTE.
- 25-delta IV skew: nearest approximately -0.25 put IV less nearest +0.25 call IV at that expiry.
- IV term spread: short-dated ATM IV (nearest 10 days, 7–21 DTE) less longer-dated ATM IV (nearest 60 days, 45–90 DTE).
- Median relative quoted spread within 20–60 DTE.
- 5-session change in ATM IV.
- Optional VIX level and five-session change, both delayed one session.

Contracts with invalid/crossed quotes, nonpositive bid, relative spread above 50%, invalid IV/delta, or very short/long expirations are excluded. These are initial fixed research design thresholds, not optimized trading parameters. For later research improve quote cleaning, liquidity filtering, maturity interpolation, cash/ETF dividend treatment, and data audit.

## 4. Evaluation protocol

- Baseline 1: historical class prior (estimated anew at each refit).
- Baseline 2: price-only model.
- Main model: identical candidates plus options features.
- Candidates: regularized logistic regression, constrained random forest, histogram gradient boosting. Fixed hyperparameters prevent a large search from exploiting noise. No deep learning needed for ~thousands of observations; consider XGBoost later.
- Choose each model's algorithm by mean log loss across four expanding development folds with a one-observation gap. No random shuffling.
- The last 20% of the common usable feature/label sessions is the holdout; each model is refit approximately monthly (21 sessions by default), only on earlier known labels. Algorithm and inputs are fixed before the holdout. The score for each holdout date comes from a model that has never seen that date or its future. The first holdout block excludes one observation at the boundary.
- Feature imputation and scaling are fit separately inside each training fold. No full-dataset fit before testing.
- Report paired holdout log loss, ROC-AUC, Brier score, accuracy and balanced accuracy; lower log loss/Brier is better. An options-vs-price difference below zero for log loss is favorable. Evaluate statistical significance and calibration in a later iteration with block bootstrap confidence intervals and reliability plots.
- Missing-chain days are not silently relabeled to the next available chain date. The models compare on the same usable dates. If VIX data is available, a date with missing chain can remain and the chain features are imputed on past training data only. Audit missingness separately.
- The last unlabeled row can produce a research probability using the final all-known-label model. It is not included in holdout metrics.

### Underlying proxy simulation (not an options strategy)

To demonstrate the connection between model probability and research backtesting, a fixed illustrative policy is evaluated: +1 when P(up) >= .55, -1 when <= .45, otherwise 0. Each position represents SPY exposure from next opening price to next closing price, both sides charged 2 bps by default (editable). This is a simplified underlying proxy; it is not executed, not a real order-fill model, not option P&L, and excludes many real-world frictions. Costs and thresholds are study assumptions, not advice. Sharpe uses zero risk-free rate and sqrt(252) scaling; missing sessions/regime shifts limit interpretation.

Options profitability needs the *same specific contract* from entry to exit. Add opening/closing bid and ask snapshots; specify selection before the open (e.g., a standard maturity bucket and nearest-ATM eligible strike), handle expiration/corporate actions, buy at ask, exit at bid, incorporate commission and quote slippage; compare call/put returns separately or use a contract-specific target. The premium can move opposite to the underlying because of volatility and time decay. This extension is not implemented and should be paper-researched separately.

## 5. Resume milestones

1. Establish reliable real-data ingestion and document timing and missingness.
2. Train and evaluate the no-options baseline and VIX-proxy model.
3. Integrate a genuine historical chain; perform ablation by IV, skew, term structure, volume.
4. Report held-out discrimination, calibration, and statistical uncertainty. Add multiple market periods / SPY-only vs QQQ as an external generalization study, not a random pooled split.
5. Publish reproducible code, data schema (not restricted data), validation tests, architecture diagram, and a transparent results notebook/dashboard.

Resume bullet today (no unverified results):
- Built a reproducible options-informed daily market-direction prediction pipeline in Python, comparing price and options-derived features using expanding-window validation, leakage-safe preprocessing, and out-of-sample probability metrics.

After genuine historical evaluation, replace with a verified version:
- Evaluated [N] trading sessions of point-in-time SPY options and price data; assessed incremental information from implied volatility, skew, and put/call flow against a price-only baseline using walk-forward holdout ROC-AUC and log loss.

Never claim a specific accuracy, Sharpe, or options trading profit unless computed on properly held-out real data.

## 6. Files

- `direction_model.py`: features, demo generator, model selection, walk-forward test, reporting and model artifact
- `tests/test_pipeline.py`: temporal alignment, causal feature checks, missing-date behavior, cost math and walk-forward smoke test
- `fetch_alpha.py`: optional historical options collector using a user's own premium API key; no requests made in this delivery
- `requirements.txt`: dependencies
- `demo_results/`: synthetic test output for demonstration only

## 7. Limitations

No real options premiums, quotes, data subscription, or market outcomes are included. No real-market evaluation was performed in this environment. Synthetic metrics are solely an engineering smoke test. The code does not authenticate provider timing, validate the exchange calendar or perform order execution; these remain required for a rigorous empirical project.

### Optional Alpha Vantage collector

The historical options endpoint is premium. Use your own authorized API key and check limits/licensing first. Do not put keys in code or Git. On macOS/Linux:

```bash
export ALPHAVANTAGE_API_KEY='YOUR_KEY'
python fetch_alpha.py --prices data/prices.csv --start 2024-01-02 --end 2024-01-12 --out data/chain_slice.csv
```

The collector defaults to at most 20 requested sessions per invocation. Explicitly increase the cap and adjust delays only after verifying your own subscription's limits. It normalizes the vendor CSV's documented options data fields into the project's schema; inspect vendor output and adapt column mapping if needed. Combine distinct, nonoverlapping slices, then run the pipeline on a multi-year dataset. The example is intentionally too short for model training.

## Review iteration: reproducibility and real-data preparation

Use the existing `.venv` with Python 3.13.5 in this workspace. `requirements-lock.txt`
records the installed versions from the reviewed environment; install with
`python -m pip install -r requirements-lock.txt` to reproduce that environment.
The broad `requirements.txt` remains the supported dependency range.

Every run now records input SHA-256 fingerprints and options-feature missingness
on usable feature rows in `metrics.json`. These fingerprints identify inputs;
they do not establish vendor timing, licensing, or complete exchange calendars.
The options-minus-price log-loss comparison also includes a deterministic paired
moving-block bootstrap 95% interval (21 observations per block, 2,000 resamples).
An interval spanning zero means the observed advantage is uncertain under this
resampling design. It is descriptive and does not correct for repeated research,
regime changes, or strategy selection. Freeze the study before real holdout use.

To import existing Alpha Vantage CSV exports without an API request, put one
vendor file per price session in a directory, named `YYYY-MM-DD.csv`, then run:

```bash
python fetch_alpha.py --prices data/prices.csv --start 2024-01-02 --end 2024-01-12 --raw-dir data/vendor_exports --out data/chain_slice.csv
```

The collector is restricted to SPY and writes a `.csv.manifest.json` sidecar with
session dates, processing time, output and price-calendar fingerprints. Snapshot
time and licensing remain explicitly unverified. API mode still uses the local
`ALPHAVANTAGE_API_KEY` environment variable. Neither mode supplies underlying
prices: export complete, consistently adjusted SPY OHLCV from your authorized
provider. Do not pass synthetic demo prices when collecting real chains.

Review findings: target construction and fold-local preprocessing are sound for
the stated daily research task. Calendar completeness and publication timestamps
remain external validation requirements. Quote filtering can change the volume
population, so the volume ratio represents eligible contracts rather than total
SPY flow. Sparse delta coverage can make skew missing. Monthly model refits and
simplified transaction costs do not represent executable option fills. Improve
these in separate, measured iterations after obtaining real data; avoid tuning
against the same holdout repeatedly.
