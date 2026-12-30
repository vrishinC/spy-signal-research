# Market-data MCP verification

**PARTIALLY COMPLETED** • 2026-12-29 UTC. The installed local gateway returned OAuth status and input schemas for both configured endpoints. The chat connector inventory had no direct provider tools. Verification used the project's read-only Codex bridge. Successful discovery provides no guarantee of future access.

| Provider | Allowlisted methods discovered | Evidence |
| --- | --- | --- |
| NexusTrade | get_price_history, get_intraday_prices, get_options_chain | Three schemas discovered. The earlier collector recorded successful calls to all three. The lead rechecked daily history. |
| Robinhood equity | get_equity_historicals, get_equity_quotes, get_equity_technical_indicators, get_equity_fundamentals, get_equity_price_book | Live SPY book and 18-symbol history verified. All five appear among the earlier collector's successful calls. Schema permits up to 75 symbols with an interval. |
| Robinhood index | get_index_quotes, get_index_historicals | VIX returned. The 2022–2026 request failed with a provider error. A shorter 2025–2026 request succeeded. VVIX, TNX and DXY were absent from this lookup. |
| Robinhood options | get_option_chains, get_option_instruments, get_option_quotes, get_option_historicals | Four schemas discovered. Earlier snapshots contain sampled instruments, quotes and five-minute option histories. |

The discovery scope covered only authorized tools. Server quotas, exact historical limits, complete contract coverage, subscription tiers and source publication timestamps remain unverified. The lead checked both feeds at 00:44 UTC on December 30. A December 30 end date still returned daily SPY data through December 28. The December 29 close was unavailable for daily evaluation at that check.

## Robinhood book diagnosis

**WARNING** • In 23 original collector snapshots ending at 22:25 UTC on December 29, 16 SPY books were fresh and uncrossed. All 16 triggered “unknown conventions” because the adapter had no session label. A separate read-only request at 22:30 UTC returned only symbol, updated_at, bids and asks, with 41 bid levels, 26 ask levels and about 13 milliseconds between book update and local receipt. The best bid did not exceed the best ask. A venue/session attribution cannot be established from this schema. A separate trade's session is insufficient. Reconciliation retains the warning and identifies the missing field.

**NOT REPRODUCIBLE** • Seven other snapshots from 20:12–21:55 ET on December 28 recorded a generic schema or data validation failure. Each logged a successful transport response and a fresh extended-hours SPY trade. The retained data omit the failed book payloads. Neither a missing side, time mismatch, different venue, entitlement, service incident nor a schema change can be isolated from these records. Time clustering alone cannot establish a provider cutoff.

The parser now selects the best levels across each side and distinguishes missing sides, restricted or partial books, invalid timestamps, wrong symbols, malformed prices and crossed markets. It keeps the unknown session warning and rejects invalid inputs. Diagnostics avoid raw payloads. Verify the next natural occurrence via the existing collector's request audit.

## Offline checks

`python -m unittest tests.test_providers_history tests.test_market_research tests.test_operations` passed 30 tests. They cover denial of disallowed methods, authentication failures, schema drift, retry bounds, caching, provider fallbacks, freshness, calendar and timing constraints, book validation, revision replay and simulation safeguards. These checks use fixtures. The live evidence above is separate.
