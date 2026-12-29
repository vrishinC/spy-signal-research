# SPY optimization 001: results and verification

The optimization experiment completed successfully. **The expanding historical prior remained the strongest pooled probability baseline.** No tuned learned arm beat it on pooled outer log loss or Brier score. Calibration did not improve the learned pipelines' proper scores in this experiment.

The final candidate for future testing is **the expanding historical prior**, selected by a separate inner search on all available history. It was not chosen from the pooled outer ranking. This is a valid negative research result; no settings were changed after seeing the real outer results.

The dataset contains 1204 matched labels. Five outer windows generated 630 predictions, with target dates from 2024-06-21 through 2026-12-23. All dates, including 2026, had been inspected in earlier work, so these results remain retrospective.

## Selected comparisons

| Arm | Log loss ↓ | Brier ↓ | Accuracy |
|---|---:|---:|---:|
| Expanding historical prior | 0.693022 | 0.249934 | 52.54% |
| Recent historical prior | 0.700947 | 0.253874 | 49.37% |
| Tuned logistic, price, raw | 0.696227 | 0.251523 | 51.27% |
| Tuned logistic, price, sigmoid | 0.701752 | 0.254272 | 49.37% |
| Tuned logistic, price + options, raw | 0.697010 | 0.251902 | 51.11% |
| Tuned logistic, price + options, sigmoid | 0.701679 | 0.254236 | 49.21% |
| Shallow boosting, price, raw | 0.695517 | 0.251177 | 51.27% |
| Shallow boosting, price, sigmoid | 0.701666 | 0.254227 | 49.52% |
| Shallow boosting, price + options, raw | 0.695484 | 0.251158 | 52.22% |
| Shallow boosting, price + options, sigmoid | 0.701720 | 0.254255 | 48.73% |
| Inner-selected adaptive policy | 0.695935 | 0.251371 | 50.79% |

The primary adaptive-policy minus expanding-prior log-loss difference is **+0.002913**, with descriptive 95% paired interval **[-0.001472, +0.007664]**. Positive favors the prior; the interval spans zero. This does not establish an improvement from the optimized selection procedure.

The raw and calibrated arms each tune parameters inside their earlier history. Their contrasts compare policies, not an isolated calibration transform at one shared parameter setting. Options comparisons within each calibrated family also span zero; full paired intervals are saved in metrics.json.

## What calibration did

The calibrated arms' small five-bin calibration gaps did not translate into better log loss or Brier score. Coarse-bin error alone is insufficient for choosing a forecasting model. The recent-prior control also performed worse than the expanding prior, showing that recent base-rate tracking did not help on this evaluation span.

Of 852 recorded sigmoid fits, including inner trials, 519 had a slope near zero. That maps predictions toward the recent calibration-window up rate, rather than adding ranking information. These counts describe fitted trial maps, not independently observed forecasting successes.

## Engineering verification

- Full suite: **55 tests passed** before the real run.
- Chronology: **4,433 fit/availability audit records**, all with last training target strictly before the upcoming prediction window.
- Frozen fold files match the saved choices; each outer `nested_selector` prediction equals its preselected arm.
- All 630 prediction rows are unique and complete across every arm.
- The final model bundle uses ordinary sklearn/LightGBM objects and scalar calibration coefficients; portability and prediction were tested.
- Streamlit AppTest loaded the new optimization run, the prior matched-options run and the synthetic legacy run without exceptions.

The source input hashes match the earlier matched-options study. No data download, external LLM job, portfolio, brokerage or trading operation was needed. Original runs were preserved.

## Run and inspect

```bash
source .venv/bin/activate
python -m src.optimize --config configs/spy_optimization_001.yaml \
  --prices data/nexustrade/spy_options_prices_2021_2026/prices.csv \
  --chain data/nexustrade/spy_reduced_chain_2022_2026/chain.csv \
  --out runs/spy_optimization_002
streamlit run dashboard.py -- --run runs/spy_optimization_001
```

Always use a fresh directory. The method is described in [OPTIMIZATION_METHOD.md](OPTIMIZATION_METHOD.md). Detailed generated results and all audit files are in `runs/spy_optimization_001`.

Historical Greek publication timing and original-release vintages remain unverified, and the option data is a reduced IV/skew/term subset with a one-session lag. This experiment improves evaluation discipline; it has not established a deployable forecasting edge. Future testing requires new completed-session inputs and forecasts recorded after the saved freeze.
