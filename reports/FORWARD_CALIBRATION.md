# Frozen intraday benchmark calibration

The original NexusTrade five-minute SPY archive and matching daily prices reproduced the frozen parameters exactly on 7,628 observations in 100 regular sessions from August 5 to December 24, 2026. The single predictor is 100 times the natural log of price divided by the first completed five-minute close, divided by the square root of minutes left (minimum five) over 390. Training standardization is already folded into intercept −0.16406603 and coefficient 2.85258758.

The December 31 issue at 15:40:12 ET used 723.19 versus 726.81 with 20 minutes remaining. The feature was −2.20490 and log odds −6.45373. This reproduces 0.1572% up and 99.8428% down or flat. A decline already observed and diminishing time amplify the input. The sigmoid approaches zero before the original numerical safeguard at ±35. No new clipping or calibration was applied.

The target is the regular close above the regular open. The first completed close differs from that open. The target incorporates price movement already observed. It cannot measure the chance of a further decline from the displayed price. The loader excludes the closing bar and timestamps inputs at completed bar ends. No future price was needed to reproduce the issue. Historical snapshots cannot prove original receipt timing or rule out later vendor revisions.

## Matched chronological validation

The first 75 sessions formed the initial training window. Five successive five-session blocks were held out with expanding training on earlier sessions only. Scores give equal weight to each session. The 1,853 issues from November 19 to December 24 share only 25 outcomes. The final model was later fit across all 100 sessions. This evaluates the fitting procedure historically, without claiming prospective results.

| Predictor | Log loss | Brier | Accuracy |
| --- | ---: | ---: | ---: |
| Intraday logistic | 0.65877 | 0.17589 | 75.05% |
| Training prevalence by fold | 0.73306 | 0.26982 | 36.00% |
| Historical frequency by ET clock | 0.73265 | 0.26963 | 36.00% |
| Last five-minute direction | 0.72775 | 0.26711 | 36.00% |
| Price above regular open | 0.48894 | 0.15144 | 83.02% |
| Empirical random walk | 0.38026 | 0.11558 | 83.94% |
| Constant 50% | 0.69315 | 0.25000 | 64.00% |

Clock, momentum and open-sign forecasts use historical frequencies with add-one smoothing. The random walk uses centered historical log increments matched by remaining minutes, counting smoothed exceedances of the opening price. Accuracy uses an inclusive 50% threshold. Open-sign and random-walk comparators beat the logistic model on both probability scores. Uncertainty is substantial with 25 sessions and correlated issues.

## Calibration and baseline

The logistic fit of realized direction on predicted log odds gave intercept +0.89754 and slope 0.36327 versus ideal 0 and 1. Mean forecast was 51.14% versus 64% observed. At probabilities up to 0.2%, eight sessions contributed 263 issues with mean forecast 0.0415% and realized up frequency 12.5%. Above 99.8%, 12 sessions contributed 170 issues with mean forecast 99.9513% and realized up frequency 91.67%. Each tail contains only one contrary session. Log loss rose from 0.7524 in the 09 ET hour to 1.1301 in the 15 ET hour despite accuracy rising from 52.0% to 85.1%. This suggests overconfidence, especially late in the day. Any correction still needs independent evaluation.

Full-training prevalence was 48%, so severe class imbalance does not explain the extremes. The intraday writer stored a null baseline, leaving the comparison blank. The display reconstructs the training prior only after December 24 for a matching model digest. The daily prior has separate provenance. No historical issue or model was modified.

## Reproduction

Run `python -m src.forward_calibration HISTORY DAILY NEW_OUTPUT` with the original intraday archive directory, matching live SPY daily_prices.csv and a new private output path. The private aggregate runs/forward/calibration.json supplies the reliability diagram, probability buckets and ET hour table. Four offline tests passed with `python -m unittest tests.test_forward_calibration`. Ruff passed. Streamlit AppTest rendered three tables and one chart without exceptions.
