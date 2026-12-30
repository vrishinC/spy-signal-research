# Risk and paper trading

The legacy completed-session simulator retains its own files. The intraday ledger in `src/paper.py` has no brokerage or network interface. Each strategy has independent $10,000 cash, no leverage, no shorts and at most one long SPY lot. A strategy name identifies the source of the signal. The options sleeve trades shares using supplied options information. A separate contract fill calculator is available for quote studies.

## Local use

```python
from src.paper import Limits, PaperBook

book = PaperBook("data/market_research/paper.sqlite", Limits(shares=1))
# Use known, regular-session quote fields and decisions available at receipt.
# book.step(at, bid, ask, targets, available=receipt, size=min(bid_depth, ask_depth))
book.reconcile()
print(book.summary())
```

Supply UTC-aware or offset-aware event time and actual availability. Omitting availability explicitly assumes instant observation for replay. Long targets are Python booleans keyed by prior, technical, options and combined. Missing keys issue no new decision. Existing positions and pending instructions remain subject to risk controls. Buy-and-hold and cash are automatic. The engine does not certify upstream signals. Only compare strategies on common eligible observations. Never turn unavailable signals into a scored flat strategy.

A queued instruction must wait for a later quote at least one second after submission. Market buys pay ask plus 1 bp. Sells receive bid less 1 bp. The per-share fee is $0.005 each side. Displayed depth must cover the whole order and the relative spread must be at most 30 bp. The engine rejects stale quotes after 120 seconds, crossed markets, unknown time zones and off-session ticks. Depth defaults to one share for a proxy. Use measured depth for quote replay. Assume unchanged displayed prices for the simulated lot. Queue priority, hidden liquidity and price impact beyond slippage are unknown.

The default exposure cap is 25% of equity including entry fees. A $250 cumulative loss or 5% peak drawdown latches a halt in that sleeve. Set `halt=True` on a new eligible tick to latch a halt across all six and queue exits. Stop the scheduler to suspend all processing immediately. A suspension never implies liquidation. Halts persist through restart. Use a new ledger after review to reset a strategy or change limits. Previous ledgers remain readable. Size and thresholds are in `Limits`.

Intraday sleeves request exits ten minutes before the scheduled NYSE close, including short sessions. No fill occurs at or after the close. If an outage prevents liquidation, the ledger carries actual exposure and requests an exit at the next opportunity. A missed exit can lose more than a configured stop. Buy-and-hold may carry shares overnight. Dividends, corporate actions, interest and taxes are excluded. Partition replays around splits.

The book marks positions to bid. Equity equals cash plus bid value, and also initial capital plus realized and unrealized P&L. Entry fees go into basis. Execution cost measures displacement from quote midpoint plus fees. Gross traded notional divided by initial capital measures turnover. Exposure is the average marked position fraction across observations. Annual return, annualized daily volatility, zero-rate Sharpe and Sortino require at least 252 observed sessions. Review coverage before using them. No observation frequency correction is applied to exposure.

## Recovery and integrity

Each SQLite transaction stores input, all states and events jointly. Identical retries return the earlier state. Conflicting retries or newly backdated inputs fail. Reopen the same path and call `reconcile()` to replay the journal. Read-only summaries use `PaperBook(path, readonly=True)`. Back up with SQLite's online backup API to a fresh private file and reconcile the copy before using it. Keep candle proxies and true quotes in separate ledgers.

## Contract quotes

`option_fill` requires an identified, tradable standard SPY contract with matching expiry, strike, right and 100 multiplier, available before submission. Use a later, fresh same-session quote before close and no later than expiration day. The requested size must fit displayed depth and spread must be at most 25% of midpoint. Per-contract default costs are $0.65 plus $0.02 adverse movement per share per side. This helper estimates a single fill. It does not track exercise, assignment or settlement. Historical TradingView options candle replays remain approximations. No automatic exercise or external order is supported.
