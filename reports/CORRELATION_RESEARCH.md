# Cross-market and options relationships

**Exploratory historical evidence.** No next-session association passed Holm correction across 22 Pearson tests. The smallest adjusted p-value was 1.00. Strong same-day relationships did not yield clear predictive information in this panel.

| Input | Paired rows | Same-day Pearson with SPY | Next-session Pearson | 95% block interval | Next-session Spearman | Partial Pearson controlling current SPY |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| VIX return | 492 | −0.7884 | +0.0745 | [−0.0033, +0.1491] | +0.0418 | −0.0231 |
| QQQ | 1,204 | +0.9497 | −0.0332 | [−0.0971, +0.0344] | +0.0024 | +0.0262 |
| IWM | 1,204 | +0.8515 | −0.0235 | [−0.0853, +0.0390] | −0.0005 | +0.0260 |
| TLT | 1,204 | +0.1074 | −0.0423 | [−0.0994, +0.0164] | −0.0136 | −0.0379 |
| GLD | 1,204 | +0.2042 | −0.0165 | [−0.0654, +0.0338] | +0.0091 | −0.0077 |
| HYG | 1,204 | +0.7262 | −0.0111 | [−0.0828, +0.0593] | +0.0128 | +0.0300 |

Same-day values use pairwise complete returns, including the last available day. Counts and inference refer to forward pairs. The strongest absolute ETF lead was XLV at −0.0593 [−0.1219, +0.0069]. The lagged changes in 30-day ATM IV, put-call skew and log put-call activity had forward correlations −0.0160, −0.0037 and +0.0166 respectively. Relative volume scored +0.0037, with values −0.0472, −0.0512 and +0.1489 across chronological thirds. The changes across subperiods caution against treating a selected correlation as a durable signal.

## Method

The research command and dataset ID are in [the daily comparison](MODEL_COMPARISON.md). The response is the next SPY close-to-close return, constructed before alignment. Predictors use fractional changes for 17 split-adjusted ETFs and the VIX, SPY volume divided by its trailing 20-session mean, and first differences of three option features lagged one underlying session. SPY is from NexusTrade. ETF and index archives are from Robinhood. The common panel is conditioned on available option sessions. There is no historical publication guarantee. VIX coverage begins in 2025 and omits interpolated observations. Index returns require consecutive closes. No forward fill is applied.

The 21-observation circular block bootstrap resamples matched pairs, 10,000 draws with seed 42. Intervals are percentile estimates. Two-sided centered p-values are Holm-adjusted across all 22 forward correlations. Dropped observations can compress gaps. Rankings, conditional probabilities above and below the full-panel median, mutual information, one- and five-session additional lags, partial correlations, OLS slopes controlling current SPY, and regime splits are descriptive only. None are inputs to fitted candidates. No causal inference is supported. No Granger lag search was added to this short, previously inspected panel.

The local run contains associations.csv with these diagnostics and subgroup counts. The splits cover trend, prior volatility regimes, stress defined by trailing 20-session volatility above its preceding 252-session 90th percentile, and third Fridays as a proxy for monthly expiration dates. Actual holiday-shifted expiries require an expiration calendar. No point-in-time macro release vintages, direct Treasury yields, dollar index, VVIX or futures were available to this study. TLT captures bond ETF returns only. The rolling.csv series compare concurrent returns over complete 5, 10, 20, 60, 120 and 252-session windows. heatmap.csv is their full-history pairwise matrix. Forward labels remain separate. A chronological test of cross-market features appears as group F in the daily study. Their log loss exceeded the expanding prior for both targets.
