# Market data connections

Use the project Python 3.13 environment and a Codex CLI on PATH. The two adapters use Codex-managed OAuth. A new installation can sign in interactively with `python -m src.providers.base_provider nexustrade` and `python -m src.providers.base_provider robinhood`. Existing authorized sessions need no login. Provider availability and pricing depend on the account. Use authorized free market data only.

## Data flow

1. `src/providers/base_provider.py` limits Codex tools per endpoint and validates the server URL, OAuth state, name and argument schema. A second allowlist check at dispatch denies any other method. There is no brokerage execution interface.
2. `ProviderManager.get(kind, primary, fallback=None, **params)` calls a provider adapter and returns normalized rows. Inspect `manager.audit` for failures and fallback. Empty results are unavailable observations. Never combine providers silently.
3. Every row identifies source, kind, symbol, session, price basis, precision, values, validation and TTL. `observed` is the event timestamp or labelled bar start. Daily equity bars map to the scheduled NYSE close. Five-minute bars require completion on a regular session grid. `published` stays null when the provider gives no release time. The local receipt timestamp supplies `ingested`, `retrieved` and the conservative availability bound `available`. The freshness check validates ordering at the requested UTC cutoff, including older rows lacking the new fields.
4. `src/data_reconciliation.py` compares like symbols, event times, sessions, precision and basis. Last-trade quotes and bid/ask books are separate observations. Invalid contract identities are excluded from option summaries. A fresh book with an unknown session still triggers a warning.
5. Each adapter has a 15-second request cache, 0.4-second minimum dispatch spacing and up to three attempts for recognized transient responses or connection timeouts with one- and two-second backoff. These are client settings. Provider quotas are unknown.

## Historical context

From the repository root, these read-only commands collect ETF and VIX histories using Robinhood. Replace the dates as needed. The ETF command refreshes the most recent cached date when extending an archive. Use a fresh directory for a new start date. The index command requests a separate VIX window.

```sh
python -m src.providers.context --start 2022-01-01 --update-through 2026-12-29
python -m src.providers.index_history --fetch 2025-01-01 2026-12-29
```

Replay cached receipts offline using `python -m src.providers.context` and `python -m src.providers.index_history`. For ETF data, use `--as-of 2026-12-29T23:00:00Z` or another timezone-aware cutoff to exclude later downloads. Each versioned export under `data/research_context` has a manifest with request end, actual range, receipt checksums, revision dates and availability. Missing trailing sessions are reported. Earlier revisions outside the overlap need a separate full retrieval. VIX exports under `data/research_indexes` are retrospective only. Reindex to the SPY calendar before differencing without forward fill. Preserve the original receipt beside every derived file.

Use the established scheduler for monitoring. Do not start a second collector against an existing installation. Keep private receipts, raw responses and local execution state outside Git. For availability and historical validation see [MCP evidence](../reports/MCP_VALIDATION_REPORT.md) and [coverage](../reports/DATA_QUALITY_REPORT.md).
