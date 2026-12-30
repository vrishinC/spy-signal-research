# Research conclusions

**Retain the prior.** The historical experiments do not establish useful incremental forecasting power. All archive comparisons are exploratory. See the [independent report](MODEL_VALIDATION_REPORT.md) for scoring definitions and uncertainty.

| Question | Measured evidence |
| --- | --- |
| Does daily ML generalize? | 630 matched targets per horizon, 30 paired probability tests. No Holm-adjusted improvement. |
| Do patterns help? | 68 of 117 combinations met the event minimum. No family-wise significant result. |
| Does options activity help? | 27 feature comparisons, minimum adjusted p = 0.634. No validated edge. |
| Do other markets predict SPY? | No significant result across 22 forward Pearson tests. Same-day QQQ correlation of 0.9497 contrasts with a forward estimate of −0.0332. |
| What explains intraday accuracy? | Much of the direction is already observable. The logistic model trailed the observed sign by 7.97 points, with a paired session-block interval of −13.08 to −2.70. |
| Can remaining direction be predicted? | The new historical refit lost 0.73613 versus 0.70853 for time alone. No reliable benefit. |
| Can paper results demonstrate profitability? | One previously inspected session and approximate fills cannot answer this. |

The original reports remain available. The historical simulation and current shadow registration use different policies. The new shadow fit has no eligible scored sessions at review. A future comparison must count missing sessions, log the data vintage and apply frozen promotion gates.
