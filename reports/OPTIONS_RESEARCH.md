# SPY options research

**No reliable incremental signal emerged.** In 27 exploratory matched comparisons, the smallest Bonferroni-adjusted p was 0.634. The archived study periods have already been inspected. No result qualifies for promotion or live use.

## Reproduction and coverage

Run `python -m src.options_surface data/nexustrade/spy_options_prices_2021_2026/prices.csv data/nexustrade/spy_reduced_chain_2022_2026/chain.csv` with licensed local inputs. The study used 1,501 NYSE price sessions and 9,646 NexusTrade contract observations from 2022-03-07 through 2026-12-23. These are selected ATM and delta points, at most eight per date. The selection itself influences count, volume, concentration and spread measures. See [original selection procedure](SPY_OPTIONS_MATCHED_001.md).

| Data | Sessions | Interpretation |
|---|---:|---|
| 0 DTE and 1–7 DTE | 0 each | No short-tenor inference possible |
| 8–30 DTE | 1,206 | Sample median relative spread 0.823% |
| Over 30 DTE | 1,206 | Sample median relative spread 0.569% |
| ATM, skew and realized spread | 1,206 | Decimal IV and signed delta |
| Term, five-session IV change | 1,205 and 1,201 | Missing legs remain unknown |
| Trailing IV rank and percentile | 955 | 252 complete sessions required |
| Open interest, changes and exposure | 0 | Tested synthetically only |
| Historical publication, ingestion and availability times | 0 | Retrospective only |

Before repair a synthetic split example paired a 50 adjusted close with raw spot 100 and selected IV 0.10 at strike 50. The fixed result is 0.20 at strike 100, invariant to adjusted-price rescaling. All archive raw and adjusted closes agree, and each supplied underlying close and OCC ticker matched the independently checked fields. This defect does not explain the prior negative finding.

## Definitions and timing

- Standard strikes use absolute distance of strike divided by unadjusted close from one. For legacy files without a raw column, close must already be as traded. Explicit adjusted price metadata requires raw spot. Declared adjusted deliverables, nonstandard multipliers, contradictory underlying closes and mislabeled SPY tickers fail validation. Absent corporate-action metadata remains an assumption.
- Timed end-of-day rows require exchange-close observed time ≤ publication ≤ retrieval ≤ availability, all timezone aware. Pass cutoff to surface or normalized_chain to reject undated or late inputs. These checks cannot establish original vintages. This archive has session dates alone, so retrospective predictors shift one full underlying session before matching. No backfill.
- Legacy study keeps 7–90 DTE. Use positive bid, noncrossed book, spread divided by midpoint ≤ 0.5, decimal IV in [0.001, 5], signed delta and nonnegative volume. At the expiry closest to 30 days within 20–45, average nearest call and put IV. Compare put minus call IV nearest ±0.25 delta within 0.15. Term is ATM near 10 minus near 60. Smile points retain observed strike/spot, expiry, side and IV without extrapolation. Legacy log put/call volume uses 20–60 DTE and adds one to both totals.
- Rank scales current IV between trailing minimum and maximum. Percentile divides average rank by 252. IV minus annualized trailing 20-session close-return volatility and the difference between their squares proxy relative pricing. They cannot measure a realized forward variance premium. Expected move fraction uses ATM IV times sqrt(30/365).
- Per tenor, sum contract volume and open interest separately. Ratios divide put by call totals. Concentration sums squared shares by strike. Relative volume divides by the preceding 20-session median with at least ten observations. OI change compares consecutive session sample totals, so membership can change. Long-holder equivalents multiply open interest by 100 and delta or by 100, gamma and 1% of spot. No dealer position or trade initiator is inferred.
- Shortest days to expiry and contract counts describe the sample calendar. Spread is ask minus bid. Median spread and median spread divided by midpoint describe the sampled books. The analysis excludes transaction execution claims.

## Matched historical comparisons

Each row adds one lagged feature to the same 11 price predictors, predicting next-session open-to-close direction. Each pair uses its own common dates, starts scoring after 300 matched observations, refits every 63 and excludes training targets at or after the first test feature date. Standardization fits training only. Logistic inverse penalty C is 0.01. Negative differences favor the addition. Intervals use 4,000 paired circular block resamples of 20 matched observations with seed 42. Two-sided centered bootstrap p values are corrected over 27 additions. Intervals are pointwise. The correction does not account for earlier studies.

| Addition | Scored dates | Δ log loss | 95% interval | Adjusted p |
|---|---:|---:|---|---:|
| log_put_call_volume | 904 | 0.001390 | -0.001495 to 0.004409 | 1.000 |
| atm_iv_30 | 904 | 0.000370 | -0.000229 to 0.001018 | 1.000 |
| put_call_skew_25d | 904 | 0.000498 | 0.000077 to 0.000928 | 0.634 |
| iv_term_10_60 | 903 | 0.000793 | -0.000045 to 0.001744 | 1.000 |
| median_rel_spread | 904 | 0.000509 | -0.000055 to 0.001406 | 1.000 |
| iv_change_5 | 899 | 0.000240 | -0.000420 to 0.000943 | 1.000 |
| iv_rank | 653 | 0.000511 | -0.000462 to 0.001571 | 1.000 |
| iv_percentile | 653 | 0.000540 | -0.000770 to 0.001883 | 1.000 |
| iv_minus_realized | 904 | -0.000154 | -0.001106 to 0.000693 | 1.000 |
| move_fraction_30d | 904 | 0.000370 | -0.000229 to 0.001018 | 1.000 |
| variance_spread | 904 | 0.000080 | -0.000225 to 0.000313 | 1.000 |
| contracts_31d_plus | 904 | -0.003039 | -0.006749 to 0.000677 | 1.000 |
| contracts_8_30d | 904 | -0.002981 | -0.006637 to 0.000686 | 1.000 |
| volume_31d_plus | 904 | -0.000147 | -0.001480 to 0.001402 | 1.000 |
| volume_8_30d | 904 | -0.000973 | -0.002898 to 0.001006 | 1.000 |
| median_spread_31d_plus | 904 | 0.000501 | 0.000049 to 0.001130 | 1.000 |
| median_spread_8_30d | 904 | 0.000619 | -0.000017 to 0.001464 | 1.000 |
| median_relative_spread_31d_plus | 904 | 0.000435 | -0.000085 to 0.001168 | 1.000 |
| median_relative_spread_8_30d | 904 | 0.000919 | 0.000150 to 0.001963 | 1.000 |
| shortest_dte_31d_plus | 904 | -0.001837 | -0.005213 to 0.001599 | 1.000 |
| shortest_dte_8_30d | 904 | 0.000526 | -0.000128 to 0.001198 | 1.000 |
| put_call_volume_31d_plus | 903 | -0.000296 | -0.001647 to 0.001128 | 1.000 |
| put_call_volume_8_30d | 904 | 0.000986 | -0.001381 to 0.003945 | 1.000 |
| volume_strike_hhi_31d_plus | 904 | -0.003456 | -0.007269 to 0.000539 | 1.000 |
| volume_strike_hhi_8_30d | 904 | -0.002307 | -0.006243 to 0.001547 | 1.000 |
| relative_volume_31d_plus | 894 | -0.001390 | -0.003665 to 0.000658 | 1.000 |
| relative_volume_8_30d | 894 | -0.000720 | -0.002539 to 0.001151 | 1.000 |
