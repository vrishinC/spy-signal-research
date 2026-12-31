# Replay and paper-view verification

**Historical archive check passed on December 31, 2026.** The December 30 recorded replay processed 78 exchange slots and one settlement step through the Python chart bridge. The test checked receipt cutoffs, non-decreasing forecast membership, no candles beyond the selected slot and delayed outcome visibility. Processing all 79 snapshots took 8.881 seconds on this machine, excluding browser rendering and playback waits.

| Recorded cutoff in UTC | Visible bars | Verified issues | Mature outcomes | Paper marks |
| --- | ---: | ---: | ---: | ---: |
| Dec 30 at 21:00 | 77 | 47 | 0 | 32 |
| Dec 31 at 10:20:14.809245 | 78 | 47 | 47 | 32 |

The platform kept the final bar and all outcomes hidden at the regular close. It did not replace missing issues with new predictions. A December 31 partial-session sample also rendered without mature labels. Counts for that session may change as additional receipts are saved. The installed paper ledger passed read-only reconciliation.

**Reconstructed archive checks.** December 24 produced 42 five-minute bars through the 13:00 ET early close with the technical rule. The logistic is excluded through its training cutoff. December 28 produced 78 bars and 77 retrospective model estimates through 16:00 ET. These are simulations under assumed immediate availability and proxy execution costs. They provide no evidence of live performance.

**Offline fixture checks.** Four replay and two portfolio tests passed. They covered changes to future prices, removed bars, training overlap, artifact mismatch, calendar closures, delayed confirmation, issue and label eligibility, paper cost basis, realized P&L, duplicate event IDs, availability alignment and read-only behavior. Ruff passed on both source and test pairs.

```sh
.venv/bin/python -m unittest discover -s tests -p 'test_tv_replay*.py'
.venv/bin/python -m unittest discover -s tests -p 'test_tv_portfolio*.py'
.venv/bin/ruff check src/tv_replay.py src/tv_portfolio.py tests/test_tv_replay.py tests/test_tv_portfolio.py
```

Streamlit AppTest rendered the portfolio, journal and replay with local data. It exercised Play, Pause, Resume, Restart, Previous, Next, source selection and the early and regular close defaults. AppTest does not verify frontend pixels, physical browser timing, keyboard behavior or real-time receipt delivery. Those checks require a browser or an active market session. See [replay instructions](../docs/HISTORICAL_REPLAY.md) for the clock conventions.
