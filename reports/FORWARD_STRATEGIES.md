# Forward strategy audit · December 31, 2026

**Experimental, reconstructed only.** Three completed simulated round trips occurred on two origin sessions. Both sessions were in the same bullish, high-volatility expansion context at entry. The apparent wins provide insufficient evidence for any strategy promotion.

## Matched development panel

The source was the chronological out-of-sample panel in [the model audit](FORWARD_MODELS.md). Each horizon starts with an independent $10,000 cash balance. Holding cash yields 0%. The always-long control uses every possible non-overlapping window on the identical horizon and dates, with the same allocation, execution and costs. Signals are independent flat BUY_SPY screens. Eligibility requires an entry before maturity. Prior positions suppress overlapping executions. Rejected screens include abstentions, unmet conditions and overlapping windows.

| Horizon | Origin sessions | Screens | Signals / eligible | Round trips | Rejected screens | Costs USD | Net return | Always long |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 5m | 10 | 734 | 0 / 0 | 0 | 734 | 0 | 0% | unavailable |
| 15m | 10 | 714 | 0 / 0 | 0 | 714 | 0 | 0% | −1.61218% |
| 30m | 10 | 684 | 0 / 0 | 0 | 684 | 0 | 0% | −0.52317% |
| 60m | 10 | 624 | 2 / 2 | 1 | 623 | 0.89 | +0.01456% | −0.03332% |
| Remaining | 10 | 734 | 6 / 6 | 2 | 732 | 1.77 | +0.08814% | +0.51457% |
| Next session | 9 | 9 | 0 / 0 | 0 | 9 | 0 | 0% | +0.27225% |

## Assumptions and limits

The entry rule requires at least 55% upward probability, an estimated return above 6 bp, positive trend, RSI at least 50, positive MACD, volume ratio at least 0.8 and either positive or flat VWAP distance or a breakout. Whole shares use at most 20% of initial capital and available cash. The proxy buys at the next five-minute close or the next regular open and liquidates at target maturity. The five-minute horizon expires at its first available execution mark. Modeled costs are 3 bp each way. These are price proxies without an executable order book. An estimated return from the current bar can differ from the eventual return from entry. This test uses fixed exits and does not measure the effectiveness of intraperiod risk exits.

All three trades won, giving a closed-equity drawdown of 0%. Intratrade losses can be larger. Mean trade P&L was $1.46 at 60m and $4.41 for remaining session. Average loss and profit factor are undefined without losing trades. Peak entry capital was under 15% in both sleeves. Omitting one origin session at a time puts mean daily P&L between $0 and $0.16 for 60m and between $0.32 and $0.98 for remaining session. These are sensitivity ranges. Session counts are too small for reliable confidence intervals or risk-adjusted inference. Returns cannot be combined across sleeves as one account.

Doubling costs, including the hurdle, left one execution from four signals. Dropping the trend gate gave six executions from eleven signals. These are exploratory variations, with no rule selected from the outcomes. All eight option strategies lack matched point-in-time contract data. Their returns, execution and assignment frequencies are unavailable.

## Display impact and checks

On 106 recorded benchmark issues from December 30–31, defaults displayed 16 state markers. Changing one setting at a time gave 7 with two consecutive confirmations, 15 with a 15-minute cooldown, 16 without hysteresis, 17 with a 60% confidence floor and 6 with 30-minute expiry. None of those probabilities entered the equity strategy.

Four deterministic tests and Ruff passed. Streamlit AppTest rendered six tables without exceptions. The reader rejects duplicate origins per horizon, improper training cutoffs, misaligned entries or maturities, and invalid prices. No changes were made to the paper ledger or original issues.
