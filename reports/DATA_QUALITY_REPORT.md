# Historical coverage and quality

**PARTIALLY COMPLETED** • 2026-12-29 collection and audit. Both daily feeds ended on December 28 at the lead's December 30 00:44 UTC check. Retain the missing-session warning and wait for an eligible observation. A five-minute close cannot substitute for an official daily input.

| Input | Observed coverage | Availability and limitations |
| --- | --- | --- |
| Archived NexusTrade SPY daily | 2,766 distinct sessions from 2015-01-02 to 2025-12-31 | Prior local export, retrospective |
| Archived SPY for matched options | 1,501 distinct sessions from 2021-01-04 to 2026-12-23 | Separate overlapping history, no deduplication across studies |
| Archived reduced SPY chain | 9,646 records, 1,206 dates from 2022-03-07 to 2026-12-23 | Selected strikes and expirations only, historical release times unavailable |
| Archived SPY intraday | 100 session JSON files | Sampled five-minute closes require separate exchange-calendar and horizon validation |
| Robinhood ETF batch | 18 instruments × 1,251 matching NYSE sessions, 2022-01-03 to 2026-12-28 | Received 2026-12-29 22:31 UTC. Regular session split-adjusted OHLCV. December 29 requested but missing. |
| Robinhood VIX | 497 observed closes from January 2025 through 2026-12-28 | Received 2026-12-29 22:32 UTC. Removed 230 flagged interpolations from 727 daily records. October 22, 2026 remains missing. |
| Two-provider monitor sample | Each provider had 330 daily SPY rows and 10 QQQ rows through December 28 | The December 29 22:25 UTC snapshot also contained 78 five-minute SPY bars and 156 five-minute option bars from Robinhood. |
| Same snapshot, option contracts | 32 NexusTrade snapshots and 40 Robinhood quote updates | Limited subsets. Vendor snapshots without verifiable bid/ask times stay unavailable for price-sensitive features. |
| Missing context | VVIX, direct Treasury yields, dollar index, index futures, point-in-time macroeconomic releases and corporate action histories | No verified data for these fields. TLT is a bond ETF. No substitute levels, inferred vintages or backfilled events. |

The ETF universe contains SPY, QQQ, IWM, DIA, TLT, HYG, GLD, XLB, XLC, XLE, XLF, XLI, XLK, XLP, XLRE, XLU, XLV and XLY. A single historical download provides a retrospective sample. The export cannot establish what earlier traders observed. Context replay filters by receipt time and records observed changes within overlapping updates. Unknown provider publication times remain null.

## Reconciliation

The original December 29 22:25 UTC snapshot matched 341 groups across providers. It flagged 214 differences at field level, comprising 111 volume, 46 low, 42 high and 15 open differences. This count measures individual discrepancies, not distinct dates. No close conflict appeared in the recorded matched groups. Matching requires the same instrument, event time, precision, session and price basis. Preserve individual source series and avoid mixing them within a forecast.

Two contract symbols had a nonstandard B1SPY root. Quarantine these from option summaries until contract terms can be verified. No assumption about their deliverable is justified. Bid and ask fields are required on books, while last-trade rows require a last price. The [MCP report](MCP_VALIDATION_REPORT.md) describes the unresolved book cases. The new checks also reject duplicate identities, invalid bars, stale spot references and crossed books for fresh option summaries.

## Verification

The context export checked OHLCV constraints, unique contiguous dates, common instrument coverage and exchange alignment. Its first receipt SHA-256 is `aaae3465b57b91badf675da38ce1452c531eacbc33a5b374af7aab7108235216`. A new download may differ as the vendor revises data. The VIX export rejects duplicate, nonpositive and non-session observations. Join observed closes to the complete SPY calendar before calculating changes. The command sequence and version rules are in [MCP integrations](../docs/MCP_INTEGRATIONS.md).

For the 30 passing offline checks see the [verification report](MCP_VALIDATION_REPORT.md). Public tests need no private history. Raw market data, local manifests and future updates stay outside version control.
