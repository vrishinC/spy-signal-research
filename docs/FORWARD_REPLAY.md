# Forward signal replay

Open **Historical Replay → Forward study**. Choose a source and horizon. Use the playback buttons, including Previous and End, to inspect individual steps. Defaults show forecast and research transitions. Select **Show every forecast and decision** to review all issues. Select a marker to inspect its associated forecast.

## Recorded issues

This view reads the independent shadow archive at the replay cutoff. It shows saved opportunities and rejections, withholding future issues and immature labels. Actual bar receipts can arrive in batches. No synthetic fills are inserted into this stream. Unavailable option books or unverifiable deliverables cannot produce contract trade markers. The existing **Recorded** tab retains the original benchmark and the separate paper ledger.

## Reconstructed walk-forward

The study reads a fixed allowlist of model inputs, probabilities and timestamps from the historical out-of-sample table. It excludes realized returns, endpoint prices and outcome fields. It uses regular-session five-minute bars and assumes immediate availability at bar close. Actual operational publication delay can make execution less favorable. A clock or input-price conflict stops replay.

Each session and horizon starts with an independent $10,000 simulated account. The rule in src/forward_signals.py screens long shares only. Use the following mark for a hypothetical entry, subject to positive volume and the 20% allocation limit. For next-session forecasts, opening fills become visible with the first completed bar of the following session. A five-minute target has no executable window in this dataset. Single-lot positions have precommitted exits at maturity. Partial fills and market impact beyond the fixed 3 basis points per side are unavailable. Running net P&L marks the open shares and deducts costs actually incurred. No simultaneous exposures, option fills or historical contract books are manufactured.

In the December 2026 study, choose December 24 and the 60-minute horizon. The 09:40 ET research signal preceded a simulated purchase of two shares at the 09:45 mark. The scheduled 10:40 exit resulted in approximately $1.46 net simulated P&L. Remaining-session trades on December 23 and 24 resulted in approximately $5.95 and $2.86 respectively. These three examples provide insufficient evidence of an edge. They are separate exploratory accounts.

## Original benchmark

The legacy reconstructed logistic chart preserves the original regular-close versus regular-open target. Its trade comparator now uses the independent three-bar technical rule, even when benchmark probabilities are visible. Earlier documentation describing benchmark-driven trades applies only to the prior implementation. Recorded forecasts and ledger history are unchanged.

## Verification

Run `.venv/bin/python -m unittest tests.test_forward_replay tests.test_tv_replay`. The synthetic tests cover a delayed fill, cost-inclusive timed exit, training boundaries, censorship of future prices and rejection labels. The managed archive was checked read-only across all historical horizons. Streamlit AppTest exercised source changes and End on the December 24 example.
