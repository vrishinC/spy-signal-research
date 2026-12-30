# Intraday paper simulation

The new local engine reconciled a historical SPY replay for December 28, 2026. This single previously inspected session cannot establish a strategy advantage. The legacy completed-session simulator and earlier TradingView study use different rules and retain their original histories.

| Sleeve | Final equity | P&L | Execution costs | Closed trades | Shares left |
| --- | ---: | ---: | ---: | ---: | ---: |
| Frozen prior | $10,002.31 | +$2.31 | $0.17 | 1 | 0 |
| Technical | $10,000.78 | +$0.78 | $1.67 | 10 | 0 |
| Buy and hold | $10,003.19 | +$3.19 | $0.08 | 0 | 1 |
| Cash | $10,000.00 | $0.00 | $0.00 | 0 | 0 |

Options-informed and combined sleeves received no eligible historical signals. Their unused starting balances provide no performance evidence. Buy-and-hold includes unrealized value marked at bid, with no terminal sale. Annual metrics were withheld.

Each sleeve started at $10,000 with one share per order. We used 78 previously saved regular-session Yahoo five-minute SPY candles. Historical spreads, receipt times and depth were unavailable. For this approximation only, assume a one-cent spread around each completed close and depth of one share. Fill on the next eligible observation with 1 bp additional adverse slippage and $0.005 per share each side. The historical prior targets long above 50%. The exploratory technical rule targets long when the current completed close exceeds the mean of the prior three closes. Intraday sleeves request a scheduled exit ten minutes before close. These are simulated prices, not executable historical quotes.

With an authorized CSV containing offset-aware candle starts in `time` and open, high, low, close, use a fresh output directory.

```sh
python -m src.paper_replay "$SPY_BARS" runs/paper_replay_001
python -m unittest discover -s tests -p 'test_paper.py'
```

The SHA-256 of the replay CSV was `482a1e73ed112bbdd88c8b6eaaf9afb0453bb1051e584d2ab6160ccc1ad5df1d`. The private run `runs/paper_20261228_A6` contains summary.json and paper.sqlite. Read-only replay reconciled every persisted transition. Eight offline tests passed for cost and P&L arithmetic, duplicate and restart handling, corrupted history, early closes, missed exits, halts, exposure, liquidity, latency, bad quotes and option conventions. These tests use controlled fixtures. See [risk management](../docs/RISK_MANAGEMENT.md) for limits and omissions.
