# Chart pattern research

**No tested detector passed the family-wise 5% threshold.** This exploratory daily SPY analysis reuses known history. It supplies no prospective evidence. Many rare patterns lack enough observations to test.

## Reproduction and controls

At efc9a67 the flag pole indexed i−20 even when i was only 10 or 15. In a deterministic 40-row fixture, changing only bars 20 onward by ±15% flipped both earlier flag types from zero to one in their respective examples. The fix withholds pole-dependent values until 20 earlier bars exist. All detector columns now pass truncation and future perturbation checks at lookbacks 10, 15, 20, 30, 40, 50 and 100. Existing historical runs remain unchanged.

The local NexusTrade SPY archive spans 1,501 NYSE sessions from 2021-01-04 through 2026-12-23. The SHA-256 of the input CSV is `6afe7989d46596f56a852b854e02fdded636d0f984ffac2098f8a2a393f228a5`. The analysis validates the exchange calendar. Historical vendor publication times and later revisions remain unknown. Detector confirmation is the earliest bar close at which the condition can be computed.

Run from the checkout with an authorized copy and a fresh output directory.

```sh
python -m unittest discover -s tests -p 'test_pattern*.py'
python -m src.pattern_research "$PRICES" runs/pattern_review --chart range_breakout
```

The run writes a local interactive candlestick chart with confirmation markers, an event log with UTC times and volume strength, and study.csv with full, half-period and regime breakdowns. See [definitions](../docs/FEATURE_DEFINITIONS.md).

## Design and uncertainty

A transition from a known inactive to active detector at session t defines an event. The outcome is the next session's close/open−1. Strictly positive returns count as up. Compare against all other eligible dates for that detector, including continuing signals. The last observation lacks an outcome and is excluded. Time-series standard errors use a Bartlett heteroskedasticity and autocorrelation consistent estimator with ten lags on the difference in up fractions. Approximate two-sided normal tests require ≥30 dates in each group. The 95% intervals are pointwise. Bonferroni adjusts p-values across all 39 detectors and three windows, including repeated definitions and sparse rows. Of 117 combinations, 68 qualified. Minimum raw p was 0.0292 for gap continuation at W=20. All adjusted p-values were 1.0. Subgroup statistics are descriptive.

For 40-bar range breakouts, up frequency fell from 52.38% across 42 first-half events to 43.10% across 58 second-half events. In high volatility it was 42.86% across 28 events versus 49.25% across 67 in low volatility. Regime warm-up excludes some dates. The 20/40/50-bar event counts were 120/100/95 and up rates were 51.67%/47.00%/48.42%. Detector frequency, parameter sensitivity and uncertainty limit interpretation.

## Default 40-bar window

Returns are unadjusted for trading costs. Δ compares up frequency to other eligible dates in percentage points. Dashes indicate unavailable estimates.

| Detector | Events | Mean next return | Up | Other up | 95% interval for Δ |
|---|---:|---:|---:|---:|---:|
| range_breakout | 100 | -0.004% | 47.000% | 54.157% | [-16.9, 2.6] |
| range_breakdown | 28 | -0.253% | 50.000% | 53.739% | — |
| volume_confirmation | 169 | -0.050% | 55.621% | 53.411% | [-5.9, 10.3] |
| failed_breakout | 98 | 0.031% | 59.184% | 53.270% | [-4.5, 16.3] |
| failed_breakdown | 30 | 0.029% | 63.333% | 53.464% | [-8.7, 28.4] |
| retest | 66 | 0.021% | 53.030% | 53.697% | [-12.5, 11.1] |
| higher_highs | 28 | 0.018% | 46.429% | 53.809% | — |
| higher_lows | 35 | 0.148% | 57.143% | 53.581% | [-13.2, 20.4] |
| lower_highs | 26 | -0.099% | 50.000% | 53.733% | — |
| lower_lows | 35 | 0.073% | 60.000% | 53.511% | [-10.3, 23.3] |
| double_top | 32 | -0.046% | 56.250% | 53.609% | [-14.0, 19.3] |
| double_bottom | 34 | 0.037% | 50.000% | 53.754% | [-20.6, 13.1] |
| head_shoulders | 2 | -0.596% | 50.000% | 53.672% | — |
| inverse_head_shoulders | 3 | 0.350% | 100.000% | 53.571% | — |
| ascending_triangle | 11 | 0.495% | 81.818% | 53.453% | — |
| descending_triangle | 8 | 0.053% | 62.500% | 53.618% | — |
| symmetrical_triangle | 24 | 0.043% | 54.167% | 53.659% | — |
| rising_wedge | 36 | 0.066% | 50.000% | 53.760% | [-20.3, 12.8] |
| falling_wedge | 11 | -0.024% | 54.545% | 53.660% | — |
| bull_flag | 14 | 0.110% | 57.143% | 53.633% | — |
| bear_flag | 15 | -0.517% | 46.667% | 53.740% | — |
| trendline_break_up | 57 | 0.160% | 66.667% | 53.138% | [0.3, 26.7] |
| trendline_break_down | 77 | 0.089% | 63.636% | 53.111% | [0.3, 20.7] |
| triple_top | 17 | -0.003% | 41.176% | 53.814% | — |
| triple_bottom | 8 | -0.011% | 50.000% | 53.687% | — |
| pennant | 12 | 0.005% | 41.667% | 53.766% | — |
| trend_channel | 16 | 0.129% | 56.250% | 53.638% | — |
| cup_handle | 1 | 0.467% | 100.000% | 53.635% | — |
| consolidation | 0 | — | — | 53.667% | — |
| trend_reversal | 115 | 0.116% | 60.000% | 53.125% | [-2.5, 16.3] |
| gap_continuation | 395 | -0.024% | 49.114% | 55.357% | [-12.0, -0.4] |
| gap_reversal | 394 | 0.008% | 53.299% | 53.803% | [-6.6, 5.6] |
| doji | 133 | -0.046% | 48.872% | 54.148% | [-14.4, 3.9] |
| hammer | 71 | 0.104% | 63.380% | 53.170% | [-0.8, 21.3] |
| shooting_star | 41 | -0.324% | 43.902% | 53.949% | [-25.2, 5.1] |
| bullish_engulfing | 46 | -0.041% | 50.000% | 53.786% | [-18.4, 10.8] |
| bearish_engulfing | 45 | 0.066% | 57.778% | 53.536% | [-10.3, 18.8] |
| inside_bar | 126 | -0.024% | 49.206% | 54.089% | [-13.9, 4.2] |
| outside_bar | 144 | -0.054% | 50.694% | 53.992% | [-12.1, 5.5] |
