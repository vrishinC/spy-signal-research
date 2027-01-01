# Independent forward research validation

**Decision on December 31, 2026 — keep all six models experimental.** Every model scored worse than a fixed 50% probability on session-weighted log loss (0.69315). Each ROC-AUC was below 0.5. Reversing predictions, changing cutoffs or choosing feature groups based on these same results would introduce selection bias.

## Historical comparison

These are reconstructed, expanding-window out-of-sample predictions. Earlier imported bars do not establish historical receipt timing. A session is the unit of analysis. Each day has equal weight and individual overlapping predictions within a day are dependent. The nine or ten distinct origin sessions are a maximum independent sample count.

| Target | Sessions | Issues | Accuracy | Balanced | Prior accuracy | Loss | Prior loss | Brier | AUC | Paired loss difference 95% interval | Coverage | Simple trades | Net bp | Drawdown bp |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| 5 min | 10 | 734 | 47.99% | 50.22% | 47.75% | .69937 | .69613 | .25306 | .44487 | [.00004, .00644] | 100% | 0 | — | — |
| 15 min | 10 | 714 | 42.62% | 43.71% | 44.70% | .70502 | .69803 | .25572 | .42206 | [.00051, .01349] | 100% | 2 | +.265 | .050 |
| 30 min | 10 | 684 | 43.61% | 43.12% | 45.56% | .70534 | .70105 | .25590 | .43386 | [−.00314, .01171] | 100% | 4 | −1.730 | 3.360 |
| 60 min | 10 | 624 | 43.58% | 40.30% | 43.27% | .70336 | .70786 | .25510 | .40860 | [−.00994, .00095] | 100% | 13 | +2.880 | 5.153 |
| To close | 10 | 734 | 46.73% | 38.04% | 41.93% | .71642 | .72397 | .26142 | .37790 | [−.01702, .00193] | 100% | 9 | +18.650 | 7.042 |
| Next session | 9 | 9 | 55.56% | 41.67% | 66.67% | .80272 | .70328 | .29986 | .11111 | Insufficient | 100% | 3 | −4.960 | 6.869 |

Source for secondary statistics is the private metrics.csv. The prior is fitted on the same earlier labels as the corresponding logistic model. Coverage uses eligible origins with observable maturity, so excludes session-end overflow and the next-session target with unobserved close. This is unrelated to collector uptime. The reported paired intervals resample circular five-day blocks within the ten-day sample, with only two blocks per replicate and no familywise adjustment. These intervals are exploratory. The next-session estimate lacks the minimum data for its longer block.

Simple trades refer to the one-share diagnostic in forward_models.metrics. It starts at $10,000, charges $0.02 per side, enters at the next completed five-minute close or next open, suppresses overlapping positions, and exits at maturity. Drawdown uses realized balances. Intratrade loss can exceed it. Forecast returns use the original reference while executions use the delayed price. A five-minute forecast has no executable holding period under that convention. The separate multi-factor rule produced just one 60-minute and two remaining-session round trips in the frozen review and zero at other horizons. No reliable conclusion about risk-adjusted returns or strategy rank is possible. No authentic options performance is claimed.

## Independent reconstruction

The read-only review matched the model file's data and feature/model source hashes. From 1,602 five-minute bars through December 30, I independently built all six label schedules, including the half day and next open. I verified the exact origin, entry and maturity columns, direction, per-fold training cutoff and Beta-smoothed baseline on 3,499 rows. I refit using a separate SciPy BFGS implementation and solved the ridge normal equations directly. The largest probability difference was 4.22 × 10⁻⁸. Expected returns agreed within NumPy allclose tolerance (absolute tolerance 10⁻¹⁰). Recomputed equal-session log loss matched the evaluation file for every horizon.

No training label reached the evaluation session. Features were computed from trailing observations. December 31 was withheld from development, and the model freeze was after the close. Only genuine issues after the freeze can count as prospective observations. No prospective estimate is established here.

Exploratory unweighted recalibration of outcome on log odds had slopes of −2.15, −1.44, −1.59, −2.62, −1.37 and −7.15 in table order. Negative slopes are a warning about directional discrimination in this sample. The fitted adjustments are unstable and unsuitable for deployment. No probabilities were altered.

## Checks and reproduction

The audit identified a remaining-session signal at the penultimate candle whose first possible equity entry coincided with maturity. The main implementation now abstains. The regression test also rejects use of a benchmark as a forward trade input. Other independent tests verify next-session labels against the future open only after receipt, duplicate rejection, half-day and holiday boundaries, transition prefix invariance, fractional-second chart anchoring and absent option books. Synthetic tests exercise both long and secured option structures, collateral, expiry and same-time rejection. No broker access or live execution was used.

Run from the repository with the locked environment.

```sh
.venv/bin/python -m unittest tests.test_forward_validation tests.test_forward_features tests.test_forward_options tests.test_forward_models
.venv/bin/python -c 'from pathlib import Path; from tests.test_forward_validation import replicate_development_review; replicate_development_review(Path.home()/"Library/Application Support/OptionsSignal/data/market_research")'
```

The first command passed 21 tests at review. The second requires the private December archive and runs/forward artifacts. It is deliberately outside automatic discovery. Browser checks and service activation are separate integration tasks.
