# OptionsSignal · January 1, 2027 verification

## Readiness and checklist

Local research and monitored simulation can continue. All candidates remain experimental. No demonstrated predictive advantage or execution approval. No brokerage interface was enabled.

- [x] Inventory, source comparison, graph query, source and state backup, baseline suite
- [x] Selection guards, receipt and settlement review, clock recovery and duplicate tests
- [x] Walk-forward metrics, strategy comparisons and limitations
- [x] Dashboard provenance, quality warnings, issue status and performance
- [x] Deploy, check archived data and locks, run regression suite and interactive checks
- [ ] January 4 ET. After 09:35 check the first five eligible outputs, worker locks and paper decisions. At 15:55 check the next-session issue. After close compare all due counts against saved records, missed intervals, power events and provider errors. Record gaps without manufacturing forecasts.
- [ ] January 5 after close. Verify the prior day's next-session issue uses the January 5 first bar open and final five-minute close, including receipt times. Record any unavailable outcome and check both sessions' ledger identities.

## What this repository does

One logged-in Mac user runs three LaunchAgents and a local Streamlit interface. Daily and five-minute research share observations and have distinct labels. The only trading state is a local simulation.

```mermaid
flowchart TD
  Providers[NexusTrade and Robinhood] --> Collector[src.market_monitor watch]
  Collector --> Receipts[Snapshots and latest.json]
  Collector --> Prior[research_forecast.issue via FrozenModel]
  Prior --> Daily[Fixed prior journal and daily labels]
  Receipts --> Worker[src.operations.watch with paper enabled]
  Worker --> Shadow[shadow.daily and evaluate_shadow]
  RH[Robinhood completed regular bars] --> Poll[session_signals.poll]
  Worker --> Poll
  Poll --> Book[PaperBook SQLite single writer]
  Poll --> B[Immutable bar receipts and intraday benchmarks]
  B --> FW[forward_archive.observe]
  Offline[forward_train and forward_seal] --> Seal[Six frozen models]
  Seal --> FW
  FW --> Archive[forward_issues]
  Archive --> Outcomes[forward_archive.records joins mature bars]
  Receipts --> Outcomes
  Receipts --> Settle[session_signals.settle]
  Settle --> Labels[Separate intraday outcomes]
  Daily --> UI[dashboard.py and tv_terminal.navigation]
  Shadow --> UI
  Book --> UI
  B --> UI
  Labels --> UI
  Outcomes --> UI
  Worker --> Health[Worker status and power evidence]
  Health --> UI
```

Graphify returned 491 nodes and 1,299 edges for vrishinC/spy-signal-research at main efc9a67. It located FrozenModel in src/live.py, the make_forecast callers LiveService.poll and src/research_forecast.py issue, and tests/test_public_checkout.py test_daily_prior_without_training_data. It found no forward_archive at this commit. Local caller inspection and runtime checks supplied the newer graph. The remote feature tip and initial clean checkout matched baf5b96. The parent workspace held separate experiments and copied research materials. The managed launchd working directory is ~/Library/Application Support/OptionsSignal. Its dashboard.py, direction_model.py, src, models, Streamlit configuration and scripts/services.py matched the checkout before changes. The deployment carries private runs and a subset of scripts. Development export and training tools stay in the checkout. Runtime source matched the updated checkout after deployment. No push.

## Ponytail audit and review

### Must fix

1. **Independent feed failure** in src/operations.py tick. An unavailable daily snapshot previously ran only the intraday poll. The shared intraday call now attempts forward publication on both paths and preserves the original collector error. Otherwise a saved benchmark could hide a missing bundle of predictions.
2. **Slot rollover** in operations.watch. Scheduling from completion could skip a bar after a long request. The next deadline uses the starting slot and retryable failures get another chance after 45 seconds within that window. Existing receipt, publication and ledger keys prevent duplicate execution. The worker does not replay expired slots.
3. **Artifact ambiguity** in live.FrozenModel and research_forecast.issue. A joblib file appearing in the benchmark directory could change inference. Explicit prior selection now rejects that condition before deserialization. Missing priors no longer break import of the worker. Paper skips the affected signal and records a warning. An unavailable model must never create a substitute probability.
4. **Misattributed history** in tv_ml. Two older forecasts shared today's frequency but carried an unavailable artifact hash starting 5daac5. Both remain visible with unverifiable provenance and are excluded from verified scoring. The archive reader initially failed on absent quality metadata on two pages. The shared explanation now states when quality was not recorded. No metadata was retrofitted.

### Should fix

5. **Stale and rounded probabilities** in tv_terminal, tv_signals and forward_ui. Ended windows, earlier issues, unresolved labels and truly settled results have separate statuses. Probability formatting distinguishes small nonzero tails from exact endpoints. Otherwise 0.00000110 could appear as 0.00% and imply certainty.
6. **Missing operational evidence** in tv_health. A healthy process alone could mask a missing horizon or late label. Health now exposes model identifiers, seal checks, a provider issue summary, pending labels and per-horizon due, saved, pending and expired slots. The holiday shows a wait message. Forward coverage covers the most recent eligible exchange session.
7. **Inconsistent close conventions** in tv_terminal. On December 31 the last Robinhood five-minute close was $723.11. Both daily providers returned $723.41. The chart compares matching timestamps and identifies the series. Historical research must keep the original endpoint convention.

### Nice to have

8. **Repeated baseline reads** in forward_ui.context. Loading the same audit per issue cost 106 calibration JSON reads for 106 issues. One verified audit per view produced the same 106 baseline values. Warm instrumented passes took 38.3 and 37.6 ms before, 29.8 and 29.3 ms after. Cold passes were 350 and 356 ms. No claim about end-to-end latency. Full archive scans and feature recomputation remain potential bottlenecks as the timeline grows.

The review covered the changed paths, their tests, local job configuration and original model consumers. No intentional shortcut comments were found by the Ponytail debt scan. No new package or daemon was added. The underlying code base still includes multiple research interfaces. Their experiments and archives have different meanings. An exhaustive line review of every historical experiment, provider uptime, lid-closed operation and a fresh reboot were outside the verified evidence.

## Model inventory

| Model and role | Version or hash prefix | Training endpoint and input |
|---|---|---|
| Fixed next-day open-to-close prior | 622f8e5ab9c1 | Labels through Dec 23, 2026. No predictors |
| Daily shadow logistic_price_rsi_breakout_flag_v1 | c56c0a7f5fd2 | Features through Dec 22, labels through Dec 23. Returns, overnight gap, range, volatility, moving average gaps, volume, RSI, range breakout and bull flag |
| Intraday close versus regular open | d3b53032718b | Through Dec 24. Price relative to first five-minute close scaled by remaining time |
| Forward 5, 15, 30, 60 minutes | d1eb8a228682, 5a99e421e347, 3c0d9749d076, a8c85f476033 | Through Dec 30. Trailing 1, 3, 6 and 12 five-minute returns |
| Forward through close and next regular session | 3f4460532cd0, a3ce5ea2b4b5 | Same cutoff and features. Next session excludes overnight return |

The constant 0.5373754152823921 is the active reference in models/spy_daily_prior.json, the daily comparison and the simulated prior rule. No future_model.joblib was found. The portable prior has a null estimator, no features and no sigmoid. The research optimization writer can produce a joblib in its own run, while the separate comparison study saves predictions. Neither automatically registers an estimator. The daily shadow registry selected experiment 8bd47704fae044d9a12162bc51b17344. Its parameters and training environment are in experiment.json. The forward bundle b76587ed50ec uses forward_core_v1, training-only standardization, logistic C 0.25 and ridge alpha 10, sealed Dec 31 at 21:41 ET. System Health displays hashes, feature schema and training endpoints. See [model study](FORWARD_MODELS.md) for replication.

At each completed bar, the worker restricts receipts to those available by cutoff, checks the seal and origin, and publishes within the same five-minute window. Fixed horizons end at the origin plus the selected interval. Remaining ends at the current close. Next session issues only five minutes before close and targets the next regular open through close. Price and time, trends, options screens and regime labels have separate roles. No active probability directly consumes options, VIX, event, sector or regime data. The UI's technical context and conditional strategy decisions do not become probability inputs. A five-session model and reliable individual uncertainty bands remain unavailable.

## Forecast evidence

The daily 630-session study gave next-day open-to-close log losses of 0.69182 for an expanding prior, 0.69458 for price logistic, 0.69492 with options, 0.69730 with cross-market inputs, 0.69277 for calibrated combined and 0.69284 for random forest. See [all daily models](MODEL_COMPARISON.md) for gradient boosting, LightGBM, XGBoost, ensemble and multiplicity checks. No daily comparison passed the adjusted tests. Intraday historical log loss was 0.65877 versus 0.48894 carrying the observed sign forward. The [calibration slope](FORWARD_CALIBRATION.md) was 0.363. No recalibration, feature substitution or promotion.

The six frozen candidates below used 3,499 correlated historical predictions on ten origin sessions, nine for next-session. Log loss is lower when better. The prior is estimated from each training fold. A constant 50% gives 0.69315. AP is average precision. ECE is absolute calibration error in ten bins. Every session receives equal weight.

| Horizon | N | Log loss | Prior | Always-up accuracy | Precision | Recall | F1 | AP | ECE |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 5m |734|.69937|.69613|.5225|.7421|.0072|.0142|.4894|.0403|
| 15m |714|.70502|.69803|.5430|.4579|.3092|.3692|.4824|.0950|
| 30m |684|.70534|.70105|.5667|.5026|.4681|.4848|.5594|.0887|
| 60m |624|.70336|.70786|.5933|.5221|.5787|.5489|.5962|.0953|
| Remaining |734|.71642|.72397|.8024|.7360|.5242|.6123|.7615|.2972|
| Next |9|.80272|.70328|.6667|.6250|.8333|.7143|.5327|.3922|

The [independent validation](FORWARD_VALIDATION.md) covers balanced accuracy, ROC, Brier, coverage and paired block intervals. Gains over estimated priors at 60m and remaining include zero. None beat 50% on log loss. The [42-feature study](FORWARD_FEATURES.md) and matched ablations show mixed effects. For example adding volatility lowered remaining-session loss by .0410 on matched rows but raised next-session loss by .0525. Ten sessions and many comparisons preclude reliable selection. No retuning against these results. Do not infer a fresh holdout from historical imports, later revisions or the single surviving ETF. Freeze new hypotheses before collection, require label maturity before training, purge overlapping windows, compare matched origins, cluster by session and control for multiple horizons. Treat future records separately from all inspected dates.

### Real observations and simulation

Four fixed-prior forecasts, two daily shadow forecasts and 106 intraday issues were preserved. Of 112 probabilities, 110 reconstructed against installed artifacts. The two earlier unverified priors remain excluded. The December 30 daily shadow predates an eligible input close. On the sole eligible settled day, December 31, the shadow and fixed benchmark scored .75892 and .77084 log loss. January 4 is pending. The 47 and 59 intraday forecasts on December 30 and 31 scored .10845 and .06934 log loss respectively. Both days finished down. These are only two distinct outcomes and cannot establish calibration or trading skill. Zero genuine forward issues were due through the January 1 holiday.

The [three simulated round trips](FORWARD_STRATEGIES.md) used delayed fills, whole shares, 20% maximum entry budget, 3 bp per side and nonoverlap. With the same rules, 60-minute net return was +.0146%, always long −.0333%, momentum −.1453%, reversal −.1664%, cash 0%. Remaining session was +.0881%, +.5146%, +.4083%, +.4795% and 0% respectively. Controls use the sign of the last bar return. Five-minute maturity coincides with earliest proxy entry. Always long repeats eligible windows and is distinct from buy-and-hold in the paper book. Annualized ratios, profit factor and options P&L are unsupported here. No verified deliverables and multiplier means no genuine options fill. The live paper ledger separately reconciled 468 strategy marks, 78 accepted ticks across six sleeves. Another 28 issues abstained. Its assumed spread is one cent.

## Operational evidence and remaining risks

1. **High, continuity.** December 30 had 29 sleep gaps and one restart gap. All 18 December 31 gaps overlapped sleep. A weekday 08:30 wake and exchange-aware idle assertion exist. Physical sleep remains possible. Short-lived feed failures can now retry. No historical issue was created for any missed window.
2. **High, research validity.** No demonstrated edge. Do not promote, tune against the inspected panel or interpret overlapping rows as independent sessions. Next steps are the January checks and continued preregistered observation.
3. **Medium, feed quality.** The two providers agreed exactly on 332 common split-adjusted daily SPY closes. Other fields, timestamps and instruments had 591 flags in the reviewed January 1 snapshot, including 215 conflicts, 166 missing values, 156 unknown conventions, 36 stale or unavailable, 10 unverified books and 8 unmatched contract or time pairs. The delayed Robinhood daily equity observation arrived at 05:06 ET. All 59 outstanding outcomes settled without modifying forecasts. Point-in-time event calendars, options histories and cross-market observations remain insufficient for additional live predictors.
4. **Medium, provenance and scale.** Locate a trusted historical copy of the older benchmark if available. Monitor full-archive reads and feature costs. The new retry logic cannot compensate for a permanently missing bar, which the contiguous history gate rejects.

## Change and test evidence

- src/live.py, scripts/verify_environment.py and src/research_forecast.py pin and identify the benchmark. src/shadow.py shares artifact validation and avoids a startup dependency on the prior. src/session_signals.py isolates a missing paper signal.
- src/operations.py shares forward publication, retries and retains missing-data flags. src/tv_health.py adds operational evidence. src/tv_ml.py, src/tv_signals.py and src/tv_terminal.py verify historic identity and present conservative labels and source differences.
- src/forward_calibration.py and src/forward_ui.py share the audit and display horizon timing and rolling metrics. src/forward_performance.py adds session-weighted diagnostics and matched controls.
- tests/test_overnight.py and tests/test_forward_performance.py cover selection, absent data, chronology, duplicates, provider failure, UI, control costs and metrics. README.md, [operating guide](../docs/OPERATIONS_AUDIT.md) and this report cover deployment and continuation.

Baseline 237 tests. Final 248 passed, with dependency checks, 74 pins, Ruff, configured mypy and JavaScript syntax checks. Test count measures cases, not line coverage. An isolated full-day exercise used private historical warm-up, synthetic session bars, a controlled clock, real frozen parameters and temporary files. Two attempts per origin produced 77/75/72/66/77/1 unique issues across the six horizons, 367 mature and one pending. The ledger reconciled 462 marks from 77 ticks. The exercise bypassed real network delivery and launchd clock timing.

Streamlit testing covered all 14 installed pages, eight horizon choices, historical inspection, diagnostic panels, rolling scores and the closing-price note. Both legacy-page errors were fixed. One later 40-second application check timed out. The full rerun completed with a 90-second ceiling. Browser checks included live candles, the 15-minute waiting state, fixed-prior history, explanations, System Health and portfolio reconciliation. Final formatting and close notice were checked with automated tests after the browser session. The deployed services passed process, lock, heartbeat, listener and ledger checks. No duplicate role or second paper process was observed.

The [operating guide](../docs/OPERATIONS_AUDIT.md) includes backup scope and rollback. Original journals, artifacts and prior snapshots matched the backup. New labels were allowed to accumulate. No live transaction, credential change or model promotion.
