# Forward options research

The isolated simulator in src/forward_options.py evaluates one contract per leg across eight independent alternatives. It has no broker interface and never writes to paper.sqlite. Only use free cash and uncovered shares from one simulated account. Resources are reserved when OptionBook.open runs in simulation.

## Evidence and eligibility

A read-only audit found 3,790 archived chain rows including 2,320 with valid status. None supplied explicit verified multipliers and deliverables. The current provider also marks the sampled chain partial. Contract-specific signals, fills, assignment frequencies, net returns and empirical comparisons remain BLOCKED. The quote archive and existing research results remain unchanged.

Forecasts must include finite expected return and probability and mature within the regular session. Accepted horizons are 5, 15, 30 and 60 minutes and remaining session. The next-session target needs a future opening reference and fresh book. The close-versus-open benchmark is excluded.

Only archived Robinhood receipts available by issuance qualify. The gate requires complete unadjusted SPY contracts with verified 100 shares, zero cash deliverable, raw synchronized spot within 0.3% of the reference, OCC identity, quotes no older than 120 seconds or their shorter TTL, positive sizes, volume, open interest, finite Greeks and IV, bid above one cent and spread at most $0.25 and 10% of midpoint. Expiry must cover the forecast. Verticals require matching expiry and side, distinct ordered strikes and at most two seconds between observations. Earliest eligible expiration and nearest combined strike distance break ties. Missing evidence withholds estimates. No dealer positioning, historical IV rank or macro data is inferred.

The experimental rule requires over 55% directional confidence, matching signed expected return and positive projected incremental P&L after costs. Bullish alternatives are long calls, cash-secured puts, bull call debit and bull put credit spreads. Bearish alternatives are long puts, covered calls, bear put debit and bear call credit spreads. Covered calls compare incremental P&L against holding shares. The overall position can still lose money. These thresholds have no validated predictive advantage.

## Execution and risk

Long legs pay ask and shorts receive bid. Costs are $0.65 plus $0.01 per underlying share per leg each way. Entry requires later matching quotes, fresh collateral and scenario checks. All vertical legs execute together. Partial combinations are rejected. Closing uses the opposite book and explicit sell-to-close or buy-to-close labels.

Covered calls reserve the entire deliverable. Cash-secured puts reserve strike times multiplier before premium. Credit spreads reserve full width times multiplier and debit spreads reserve paid premium. Fees and slippage are reserved. Encumbered shares, premium and cash cannot be reused. Explicit early assignment can transfer shares. Normal expiration uses intrinsic value with an explicit short assignment decision within one cent of strike. Vertical settlement assumes simultaneous hedge resolution. Pin risk, forced liquidation, delays or broken combinations could exceed modeled loss. No short share balance or margin facility is provided.

Expiration uses intrinsic payoff. Earlier scenarios use a European zero-rate, zero-dividend approximation with a linearly decaying initial midpoint correction, observed spread and parallel IV shock. The ITM estimate is a risk-neutral expiry proxy. American exercise and actual assignment frequencies are unmodeled. A move to the forecast mean is one scenario and cannot establish expected profitability.

## Checks

Seven tests passed using .venv/bin/python -W ignore -m unittest tests.test_forward_options. Deterministic fixtures cover all eight alternatives, break-even and loss bounds, delayed and adjusted books, repeated collateral attempts, assignment, pin risk, paired fills, explicit closes and cash conservation. Real-market performance remains unverified.
