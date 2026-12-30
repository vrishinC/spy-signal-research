# Independent model and simulation review

**Recommendation — retain the prior and collect prospective evidence.** The daily candidates showed no statistically reliable improvement. The intraday model reproduced the published accuracy but lagged an observable benchmark. No evidence supports automatic promotion.

The [evaluation protocol](../docs/VALIDATION_PROTOCOL.md) preceded the independent private archive review. Historical summaries were already public in the project. The validator wrote separate label, refit, metric, resampling and accounting code in [src/validation.py](../src/validation.py). All results below are retrospective. The material needed for a prospective decision does not yet exist.

## Intraday replication

**PASS** for numerical replication. Across 100 complete regular sessions, independently reconstruct the price signal from the first completed five-minute close and elapsed time. Fit a standardized, session-weighted logistic regression on 75 prior sessions, expanding every five sessions. Every timestamp uses a completed bar and excludes the session's final close. November 19 through December 24, 2026 contributed 1,853 eligible predictions, including two short days. All were scored. Only 25 session clusters inform the comparison and serial dependence remains possible.

| Target and predictor | Session-weighted accuracy | Log loss | Brier |
| --- | ---: | ---: | ---: |
| Close vs open, intraday model | 75.05% | 0.65877 | 0.17589 |
| Close vs open, expanding prior | 36.00% | 0.73306 | 0.26982 |
| Close vs open, time and current sign vs open | 83.02% | 0.46693 | 0.14414 |
| Close vs current price, separate logistic refit | 39.34% | 0.73613 | 0.26890 |
| Close vs current price, time-only prior | 44.33% | 0.70853 | 0.25765 |

The time benchmarks use training-only up counts plus one over observations plus two in each bucket, with conditioning on the contemporaneous price relative to the official open for the first target. This assumes the official opening print was observable at the first five-minute decision. The observed sign alone classified 83.02% correctly. The remaining-direction refit uses the same signal with its own forward labels. Simply extrapolating the sign vs open achieved 58.18% on that separate target. No execution price or profit is inferred.

| Eastern decision time | Sessions | Final model | Observed sign | Remaining refit |
| --- | ---: | ---: | ---: | ---: |
| 09:35–10:55 | 25 | 56.94% | 66.82% | 38.35% |
| 11:00–13:55 | 25 | 77.44% | 86.83% | 36.56% |
| 14:00–15:55 | 23 | 85.14% | 91.12% | 47.64% |

**WARNING** for calibration and benchmark choice. Final-direction accuracy had a five-session moving-block 95% interval of 67.52–82.86%. Its difference vs the observed sign was −7.97 percentage points [−13.08, −2.70]. With equal session weights, balanced accuracy was 76.91%, precision 88.36%, recall 70.27%, F1 78.28%, ROC AUC 0.860. Raw bar counts were 579 true negatives, 114 false positives, 354 false negatives and 806 true positives. In the top probability decile bin [0.9, 1], mean prediction 97.65% exceeded observed 88.19%. These bins contain repeated observations of the same outcome.

**INSUFFICIENT DATA** for a probabilistic advantage. Model minus prior loss was −0.07428 [−0.37896, +0.25166], Holm p = 0.657. Against the time and sign reference the difference was +0.19184 [−0.07200, +0.49435], Holm p = 0.586. The remaining-direction model minus time-only loss was +0.02760 [−0.01211, +0.08160], Holm p = 0.586. Intervals are nominal and the sample spans only five blocks of five days. Neither high late-day accuracy nor this short historical replay validates a profitable strategy.

## Daily studies

**PASS** for archived label, timing and score replication. The original optimization archive contained 630 predictions per arm. All 4,433 recorded fit windows with prediction dates ended their labels before the forecast window. Reconstructing the expanding prior from archived training labels and checking open-to-close outcomes against daily bars gave 0.693022 loss for the prior. The nested selector scored 0.695935, a difference of +0.002913 [−0.001560, +0.007684], p = 0.213. No archived arm beat the expanding prior.

**PASS** for [the candidate comparison](MODEL_COMPARISON.md) on saved predictions from run `e940305e0b9647cea901547c94b169bb`. Both targets had 19 matched prediction series across 630 of 637 sessions (98.90%). Independently checked next-exchange-session labels, logged training cutoffs, logistic fold membership, loss, Brier, accuracy, balanced accuracy and AUC for all probability arms. All 30 paired comparisons returned Holm p = 1.00. Calibrated H minus prior loss was +0.000944 [−0.001846, +0.003809] for open-to-close and −0.001259 [−0.008512, +0.005862] for close-to-close. Hard decisions are excluded from the probability family. The static prior learned after these target dates is ineligible for these historical comparisons.

**WARNING** for revisions and selection. Among 1,501 overlapping daily rows, the later cache had different high, low and volume on December 23, 2026. Open and close agreed throughout. The latest feature session for this daily study was December 22. Missing complete cases, reused historical periods, a selected ETF universe, absent historical release vintages and unknown options publication times constrain generalization. Audit logs cannot independently prove that every underlying feature was available at its assumed cutoff. Historical model fitting was independently rerun only for the intraday study. The daily audit recomputes outcomes and scores from saved predictions. **NOT VERIFIED** for prospective performance and cross-provider intraday equivalence.

## Paper accounting and regression tests

**PASS** for historical accounting. Read-only reconstruction from the [paper study](PAPER_TRADING_REPORT.md) checked 78 quote ticks, 23 fills and six balances, including cash, position, basis, realized and unrealized P&L, fees, costs, turnover and equity marked at bid. The historical prior finished at $10,002.31, technical at $10,000.78 and buy-and-hold at $10,003.19 with one share open. Cash, options and combined stayed at $10,000. The latter two lacked signals. Candle spreads, delay and depth are approximations. **INSUFFICIENT DATA** for risk-adjusted performance.

Five deterministic tests passed, covering horizon swaps, duplicate weighting, multiplicity and block edge cases, corrupted accounting and repeated polling. The integration fixture used five mocked completed closes. Technical signals began on bar four and compared against the prior three closes, consistent with replay. Synthetic checks establish control behavior only.

## Reproduction

Use the locked environment and authorized private inputs. Set PRICES to the original SPY daily CSV, DAILY to the later daily cache through December 24, HISTORY to the 100-session intraday JSON directory and ARCHIVE to the original spy_optimization_001 run. The output must be a fresh path. The original local result is `runs/independent_audit_A5.json`, including calibration bins and paired uncertainty. Git excludes private inputs and outputs.

```sh
python -m unittest discover -s tests -p test_validation.py
python -m src.validation --prices "$PRICES" --daily "$DAILY" --history "$HISTORY" \
  --archive "$ARCHIVE" --candidates runs/candidates/e940305e0b9647cea901547c94b169bb \
  --ledger runs/paper_20261228_A6/paper.sqlite --output runs/independent_replay.json
```
