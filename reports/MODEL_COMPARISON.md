# Daily SPY candidate comparison

**Historical exploratory replay, 2026-12-29.** No reliable advantage over the expanding prior. Keep the frozen historical prior in place. No retrospective candidate was deployed or used for trading. This study reuses historical dates already inspected by the project.

## Results

The two columns show separate mean natural-log losses. Lower is better. The first target compares next-session close to that session's open. The second compares next-session close to the feature session's close. Ties count as down or flat.

| Forecast | Open to close | Close to close |
| --- | ---: | ---: |
| A. Expanding prior | 0.69182 | 0.68978 |
| Prior from last 84 eligible rows | 0.69243 | 0.69230 |
| B. Price logistic | 0.69458 | 0.70211 |
| Rolling 252-row price logistic | 0.69502 | 0.69422 |
| C. Price + technical | 0.69889 | 0.69702 |
| D. Price + patterns | 0.69337 | 0.69268 |
| E. Price + options | 0.69492 | 0.69880 |
| F. Price + cross-market | 0.69730 | 0.69367 |
| G. Combined | 0.69416 | 0.69600 |
| H. Combined + regime | 0.69429 | 0.69602 |
| H with inner-fold sigmoid calibration | 0.69277 | 0.68852 |
| Random forest | 0.69284 | 0.69305 |
| Histogram gradient boosting | 0.69690 | 0.69062 |
| XGBoost | 0.69828 | 0.69206 |
| LightGBM | 0.69739 | 0.69018 |
| Equal-weight tree and H ensemble | 0.69491 | 0.69128 |

For open to close, calibrated H minus prior was +0.00094 with a 95% interval of [−0.00185, +0.00381]. Brier scores were 0.24980 and 0.24934. Both scored 52.86% accuracy. For close to close, the difference was −0.00126 [−0.00851, +0.00586]. Brier scores were 0.24767 and 0.24832. Both scored 55.56% accuracy. No gain passed Holm correction across 30 probability comparisons covering both targets. Each adjusted p-value was 1.00. These nominal intervals do not account for past research choices.

Hard classifications served as directional checks. Always up scored 52.86% and 55.56%, five-session momentum 49.84% and 47.78%, and previous-session direction 50.48% on both targets. The CSV also contains mechanically clipped log losses for these deterministic decisions. They are excluded from probability inference. The published 53.74% prior was estimated after these target dates and is reserved for prospective open-to-close evaluation.

Raw H beat the prior in only one of five test blocks for each target. On open-to-close sessions its excess loss was +0.00566 in downtrends (51), −0.00042 sideways (365) and +0.00661 in uptrends (214). The largest mean absolute standardized H coefficients were hammer (0.0252) and 20-session TLT momentum (0.0198) for open to close, and shooting star (0.0199) and ascending triangle (0.0191) for close to close. Coefficients measure fitted sensitivity and can vary with collinearity. They do not establish economic significance.

## Design and coverage

The feature-session cutoff is the completed regular trading day. The archive supplies revised end-of-day bars and reduced contracts without verifiable historical publication times. Options are lagged one complete exchange session before matching. The same-session ETF inputs assume prices are observable before forecast issuance. Closing prices provide a direction label only. No fill or price after fees is asserted. A close-to-close return starting at a price known at decision time is not an executable return.

The common complete-case panel covers 630 of 637 target sessions (98.90%) from 2024-06-11 through 2026-12-23. Seven sessions dropped in three gaps (2024-10-03, 04 and 07, 2025-07-22, 2026-05-15, 18 and 19). Selection on data completeness can bias coverage. Each target is constructed on the full SPY calendar before filtering. Training begins 2022-03-30. Five expanding folds use 539 to 1,043 training rows, each followed by a one-row purge and 126 test sessions. Weights and benchmark frequencies remain fixed within each fold. No computed feature or training label extends into the forecast window. The scoring interval and panel depend on the available archive.

Logistic regression uses training-only normalization. Three purged 63-row inner validation blocks select C from 0.001, 0.01, 0.1 by log loss for each group and fit a sigmoid to the selected out-of-fold probabilities. H receives a separate calibration comparison. The four tree models use H features, 64 estimators or iterations and depth two. The ensemble averages their probabilities and raw H. See [the protocol](../docs/VALIDATION_PROTOCOL.md) for 10,000 paired circular bootstrap draws with seed 42 and 21 eligible sessions per block. Blocks bridge missing dates. The sample cannot establish prospective performance.

## Reproduction

Run from the checkout with the locked environment and licensed inputs. Use actual paths to the archived files. The context directory holds exactly the 17 comparison ETF CSVs, with SPY ignored. The VIX file supplies date and close. Missing VIX dates remain missing.

```sh
python -m src.candidates --prices "$PRICES" --chain "$CHAIN" --context "$CONTEXT" --vix "$VIX"
python -m unittest discover -s tests -p test_candidates.py
```

Run `e940305e0b9647cea901547c94b169bb` under `runs/candidates/` used dataset `7126cfd4f11ac9b6eb68d2d6b2fdc9dddf29c3118d2d42609f29ded8135b82fd`. Each run writes a new ID, source and data checksums, dependency versions, feature groups and settings in experiment.json. Predictions are the retained artifact. No deployment model is serialized. audit.csv records training windows and tuning. metrics.csv, calibration.json, importance.csv and stability.csv retain the detailed results. The [correlation study](CORRELATION_RESEARCH.md) uses the same inputs.
