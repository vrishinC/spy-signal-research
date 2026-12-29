# Real SPY input readiness

## Calendar validation

Real `src.train` runs enforce `exchange_calendar: NYSE` before creating next-session
labels. CSV and Parquet pass the same OHLCV and calendar checks. Every session
between the input's first and last dates must exist; holidays, weekends and other
non-session rows are rejected. Special closures and early closes use the pinned
`pandas_market_calendars` schedule. The latest session must have closed at validation
time. Date fields must be timezone-naive session labels, not intraday timestamps.

Optional inclusive `price_start` and `price_end` bounds in `configs/config.yaml`
also detect missing leading/trailing sessions and reject rows outside the declared
study interval. Without bounds, completeness is checked only within the supplied
span. Context price files are checked within their own spans and aligned without
forward filling. The price manifest records calendar, checked span, session count
and validation time. Synthetic `--demo` runs explicitly bypass calendar checks;
the fictional weekday calendar is not an exchange calendar.

Calendar library documentation: https://pandas-market-calendars.readthedocs.io/en/latest/usage.html

## One contract universe

`direction_model.eligible_chain` supplies both the base IV features and advanced
activity features. It normalizes call/put aliases and whitespace, rejects duplicate
session/expiry/strike/type keys, and requires a matching underlying session,
7–90 DTE, positive finite strike and bid, finite noncrossed ask, relative spread
at most 50%, decimal IV in [.001, 5], finite nonnegative volume, and finite signed
delta in [-1, 1] with calls nonnegative and puts nonpositive.

The separate DTE buckets still define different measures; all begin with the same
eligible contract universe. Optional gamma and transaction counts must be finite
and nonnegative. Invalid optional values become missing. If any eligible contract
in a feature's bucket lacks that measure, its aggregate remains missing. Missing
chain sessions are never converted to zero activity. These measures do not identify
trade aggressors or dealer inventory.

## Continuous evaluation accounting

Classification scores remain on the common eligible prediction dates. Strategy and
benchmark return statistics use every underlying session from the first to the
last holdout target date. Intraday policies open and close only on available
signals, hold cash on missing-signal sessions and incur no costs on those cash
sessions. Missing days count in annualization. A neutral probability is never used
to invent a position on a missing day, including when the threshold is 0.50.

Buy-and-hold enters at the first execution open and marks to every session close,
including days without model predictions. It captures intervening drawdowns and
charges one entry and exit. It retains overnight exposure and excludes cash
distributions, so its exposure differs from the intraday policies.

New `backtest_*.csv` and `buy_hold.csv` use `execution_session` indexes.
Backtests include `signal_available`; benchmark output includes `gross_equity`.
`metrics.json` records `evaluation_calendar` and the cash policy.
`holdout_predictions.csv` retains its feature-date index and explicit `target_date`.
The dashboard uses execution dates to align net curves for new artifacts and
preserves the legacy display for older saved runs. Use fresh run directories;
prior reports are not rewritten.

## Run with authorized exports

From the project directory:

```bash
source .venv/bin/activate
python -m pip install -r requirements-lock.txt
python -m unittest discover -s tests -v
python -m src.train --config configs/config.yaml \
  --prices data/prices.csv --out runs/spy_baseline_001
python -m src.train --config configs/config.yaml \
  --prices data/prices.csv --chain data/chain.csv --vix data/vix.csv \
  --out runs/spy_options_001
streamlit run dashboard.py -- --run runs/spy_options_001
```

For prices/options attribution, compare A_baseline with E_combined inside the
options run, where prediction dates match. A separate price-only run can have a
different calendar and holdout boundary. Omit optional VIX when unavailable; do not
replace real inputs with synthetic values.

Regression coverage includes holidays, Hurricane Sandy closures, early-close
completion, CSV/Parquet parity, missing boundary sessions, malformed contracts,
optional-field coverage, missing-signal cash/costs/annualization, and benchmark
drawdowns on omitted signal dates. An end-to-end test trains on fabricated values
placed on actual historical exchange dates and checks exported calendars and
manifests. This verifies engineering behavior, not real SPY predictive performance.

## Verification result (2026-12-24)

- Full suite: 43 tests passed, including 18 new readiness regressions.
- Full default demo completed using all four model candidates and six feature groups.
- Streamlit AppTest loaded the existing legacy artifact and the new execution-calendar
  artifact without exceptions.
- Calendar dependency and its new transitive dependencies are pinned in
  `requirements-lock.txt` and installed in the project virtual environment.

Existing NumPy/scikit-learn/calendar deprecation warnings and constant-feature
correlation warnings are non-fatal. No real SPY dataset was used in these checks.

## Remaining external requirements

Historical-data access remains separate from these checks. Codex-managed NexusTrade
OAuth and the real price/reduced-options exports have since been verified; see
SPY_REAL_001.md and SPY_OPTIONS_MATCHED_001.md for exact scope. Future exports still
need provenance, adjustment basis, quote/publication timestamps and a documented
feature cutoff. Historical Greek publication timing remains unverified. The pipeline cannot authenticate source records or
infer point-in-time availability from a session date. No real market-data download
or market-performance validation is implied by passing the tests.

## Matched-options extension

The matched-study extension passed the full 47-test suite, including new cases
for options whitelisting, complete-calendar lagging across missing chain dates,
fixed holdout boundaries and exactly aligned price/options predictions.
`holdout_start_date` pins the first eligible holdout feature date; each arm shares
the same eligible rows and expanding folds. `G_price_options` adds only the selected
options columns to A_baseline. The main paired uncertainty and the prespecified
fixed-logistic-family comparison are saved separately in metrics.json.

The historical export used for spy_options_matched_001 contains a reduced subset
of actual contract rows. Full-chain activity features are deliberately excluded.
See SPY_OPTIONS_MATCHED_001.md for the actual data gate, results and timing limits.
