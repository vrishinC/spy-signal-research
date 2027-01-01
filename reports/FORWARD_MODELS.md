# SPY forward research · December 31, 2026

**Research only. None promoted.** No core candidate beat the constant 50% probability on session-weighted log loss. Despite nominal gains over the estimated historical baseline at 60 minutes and through the close, both paired difference intervals include zero. These sparse, highly dependent observations cannot establish profitability or calibration.

## Targets and timing

The existing session close-versus-open logistic is preserved separately. It never serves as a forward probability. This analysis uses 1,602 validated five-minute Robinhood bars from 21 complete NYSE sessions December 1–30. The December 24 early close is included. December 31 and later prices and labels were excluded. Historical intraday bars include retrospective imports with later receipts, so the following are **reconstructed** estimates using as-if bar-end availability. They do not establish delivery latency, historical vintages or a prospective record.

Each origin t denotes a completed regular five-minute bar ending before the NYSE close. A positive target requires a strictly positive simple return. The 5, 15, 30 and 60 minute returns compare the close at t+H to the close at t. Later-than-close targets are absent. Remaining compares that session’s final close to the close at t. Next uses only the penultimate five-minute bar as origin and compares the next exchange session’s final close to its regular open, excluding the overnight gap.

Feature cutoff is the completed bar t. A new live issue also requires a post-freeze observation, receipt of every input by the current issue window and a valid continuous exchange sequence. The first modeled execution is the next completed bar close at t+5, or next regular open for a precommitted next-session trade. The 5-minute target matures at that first proxy so no execution result is reported. A forecast return from t is not an expected realizable return after execution delay.

## Design

Independent logistic and ridge models use trailing one, three, six and twelve completed-bar returns across sessions. Each training session has mass one, each eligible origin equal within its session. Within-fold weighted standardization precedes L2 logistic C=0.25 and expected simple return regression with ridge penalty 10. No threshold, probability clipping, calibration or model selection used the prospective sample. The frozen coefficients are JSON, versioned by a digest of specification and parameters. The independent prior uses the mean training-session up fraction with one positive and one negative pseudo-session.

Expanding walk-forward validation begins December 16. All training labels mature strictly before midnight Eastern on the origin day, including a purge of unmatured next-session labels. Same-session target windows can overlap inside a fold. No target crosses from fitting into evaluation. The 3,499 OOS rows correspond to just ten origin sessions and nine for the next target. Coverage refers only to the scheduled historical evaluation universe with mature labels. It does not measure service uptime. Effective sample size can be smaller than the session count.

Freeze 2026-12-31T21:28:45.608851+00:00. Latest historical receipt 2026-12-31T05:06:49.838259+00:00.

| horizon | version | sessions | predictions | coverage | accuracy | balanced_accuracy | baseline_accuracy | brier | roc_auc |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 5m | d1eb8a228682 | 10 | 734 | 1.00000 | 0.47995 | 0.50222 | 0.47751 | 0.25306 | 0.44487 |
| 15m | 5a99e421e347 | 10 | 714 | 1.00000 | 0.42615 | 0.43715 | 0.44697 | 0.25572 | 0.42206 |
| 30m | 3c0d9749d076 | 10 | 684 | 1.00000 | 0.43611 | 0.43118 | 0.45556 | 0.25590 | 0.43386 |
| 60m | a8c85f476033 | 10 | 624 | 1.00000 | 0.43576 | 0.40296 | 0.43273 | 0.25510 | 0.40860 |
| remaining | 3f4460532cd0 | 10 | 734 | 1.00000 | 0.46734 | 0.38039 | 0.41929 | 0.26142 | 0.37790 |
| next | a3ce5ea2b4b5 | 9 | 9 | 1.00000 | 0.55556 | 0.41667 | 0.66667 | 0.29986 | 0.11111 |

## Matched probability benchmarks

Lower natural-log loss is better. Clock and momentum estimate prior half-hour and most recent bar-sign conditional event rates respectively with Beta(1,1) smoothing. The random-walk directional reference is symmetric. Difference equals candidate minus historical prior. The two-sided 95% circular bootstrap uses 10,000 draws and seed 42 on paired session-average loss differences with five-session blocks intraday, 21-session blocks for next. Fewer than two blocks yields no interval. These are exploratory, unadjusted intervals across multiple comparisons. No significance claim or promotion decision is made.

| horizon | log_loss | baseline_log_loss | clock_log_loss | momentum_log_loss | random_walk_log_loss | loss_difference | loss_low | loss_high |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 5m | 0.69937 | 0.69613 | 0.70249 | 0.69824 | 0.69315 | 0.00324 | 0.00004 | 0.00644 |
| 15m | 0.70502 | 0.69803 | 0.70495 | 0.70150 | 0.69315 | 0.00700 | 0.00051 | 0.01349 |
| 30m | 0.70534 | 0.70105 | 0.70735 | 0.70672 | 0.69315 | 0.00429 | -0.00314 | 0.01171 |
| 60m | 0.70336 | 0.70786 | 0.72590 | 0.71163 | 0.69315 | -0.00449 | -0.00994 | 0.00095 |
| remaining | 0.71642 | 0.72397 | 0.74144 | 0.73459 | 0.69315 | -0.00754 | -0.01702 | 0.00193 |
| next | 0.80272 | 0.70328 | 0.69758 | 0.91620 | 0.69315 | 0.09944 | — | — |

## Execution sensitivity

A diagnostic simulation opens one long share from $10,000 only when probability is at least 50% and the forecast move times reference price exceeds $0.04. It assumes $0.02 per side, no overlapping positions, and exits at maturity. Drawdown is realized-equity peak to trough. Values below are fractions. For next-session decisions the reference magnitude is proxied with the origin close because next open is still unknown. Actual fills, spread, intermediate drawdowns and opportunity costs can differ. These diagnostics never update the portfolio.

| horizon | simulated_trades | simulated_return | max_drawdown |
| --- | --- | --- | --- |
| 5m | 0 | — | — |
| 15m | 2 | 0.00003 | 0.00000 |
| 30m | 4 | -0.00017 | 0.00034 |
| 60m | 13 | 0.00029 | 0.00052 |
| remaining | 9 | 0.00186 | 0.00070 |
| next | 3 | -0.00050 | 0.00069 |

## Feature ablations

Each entry is the change in log loss from adding one feature group to core on matching training and evaluation observations. Negative values favor the expanded model. Core samples vary by warm-up. Trend was favorable on all five intraday horizons in this short history, while chart patterns worsened all six. Momentum improved all six in sample comparisons. No group was selected for publication. Synchronized options and cross-market factors were excluded for lack of established historical availability.

| horizon | momentum | patterns | trend | volatility | volume |
| --- | --- | --- | --- | --- | --- |
| 15m | -0.00478 | 0.00511 | -0.00811 | 0.00183 | 0.00053 |
| 30m | -0.00737 | 0.01173 | -0.01270 | 0.00612 | -0.00049 |
| 5m | -0.00063 | 0.00099 | -0.00153 | 0.00109 | 0.00030 |
| 60m | -0.01750 | 0.00189 | -0.02095 | 0.01033 | -0.01001 |
| next | -0.09225 | 0.00144 | 0.07035 | 0.05246 | 0.11415 |
| remaining | -0.02485 | 0.01220 | -0.09430 | -0.04100 | -0.01504 |

## Reproduction

Run `.venv/bin/python -m scripts.forward_train "<market_research path>" --out runs/forward-replication` against the same private snapshot and an unused folder. The script exits before overwriting prior artifacts. models.json retains the data fingerprint, source hashes, fitted parameters and versions. oos.csv retains matched historical predictions, signals’ inputs and realized labels for evaluation only. Use metrics.csv, ablations.csv and regimes.csv for diagnostics. Holdout registration and 252 independent prospective sessions remain separate requirements under the existing protocol.

Six offline tests exercise shortened sessions, target definitions, missing grids, held-out dates, future-label invariance, late receipts, version tampering, expected probabilities and minimum interval sample sizes. Ruff passed.
