# Historical replay

Open **Historical Replay**. Choose **Recorded** to audit what was available to the system, or **Reconstructed** to explore a retrospective price simulation. Dates are NYSE trading sessions. The clock and date controls use New York time. The progress display also shows the exact UTC cutoff.

1. Pick a session, chart timeframe, model and start and end candle. Start sets the initial cursor. Earlier observations in that session remain visible for context and indicator warm-up. The recorded portfolio can include positions carried from earlier days.
2. Select 1×, 5×, 10×, 25×, 50× or 100×. Play advances one selected chart interval at a time. At 100× a five-minute bar takes about three seconds, so a full regular session takes about four minutes. Browser throttling, sleep and rendering can slow playback. The player never skips multiple steps to catch up.
3. Pause and Resume preserve the cursor. Previous and Next move one exchange interval and pause. Restart returns to the selected start. Changing the source, date, timeframe, model, start, end or paper sleeve restarts the view.
4. Inspect signal markers, probability dots, the latest position and the forecast table. Expand **Studies and playback assumptions** to choose overlays, indicator panes and pattern detectors. For recorded order details use **Trade Journal**. **Paper Portfolio** includes the independent sleeves, risk limits and interactive equity, costs, daily P&L, drawdown and closed-trade charts.

## Recorded clock

Five-minute Robinhood SPY candles need a complete bar, valid exchange convention and an actual receipt by the cursor. The first valid received version is preferred. Each step includes receipts and issues in the five-minute slot beginning at the selected candle end. The UTC progress clock shows the latest eligible instant in that slot. Earlier delayed candles can arrive as a batch. A slot without a receipt may keep the same view. An empty probability indicates that no verified issue exists at that bar end. No inference substitutes for a missed observation.

The display accepts intraday issues with matching timestamps, artifact, input receipt and probability. Outcome eligibility requires a matching forecast ID, target maturity and recorded availability. When the selected range reaches the session close, an optional final settlement step includes later recorded end-of-session data. The view still excludes subsequent sessions. Rewinding removes labels and events that were unavailable at the earlier cutoff.

The recorded ledger is opened in SQLite read-only mode. Only ticks available by the displayed UTC cutoff enter the view. Decisions, fills, rejected transactions, cancellations and missed exits retain their original receipt times. A decision square is separate from the B or S fill. A sell closes the long position. A gray dot can represent an explicit paper abstention. See [risk management](RISK_MANAGEMENT.md) for sizing and fee assumptions. P&L is cumulative from each sleeve's initial $10,000, including any prior days. The stand-alone portfolio chart uses historical candle context and should not be used for point-in-time attribution.

## Reconstructed clock

Only complete sessions on the NYSE grid are offered. Exchange bar end stands in for historical availability. Vendor revisions and actual publication latency are unknown. The displayed timeframes are 5m, 15m, 30m and 1h. Short final intervals end at the actual close. Inference and simulated execution remain on the five-minute grid irrespective of the aggregation used for display.

The frozen logistic is available only after its training cutoff of December 24, 2026. It uses the first five-minute close, current completed close and time left to estimate the probability of the final close exceeding the regular open. It emits no signal on the final bar. Reconstruction uses the first regular bar's open and last completed close to determine the label at maturity. The target differs from the remaining return after the forecast. The comparison rule uses no fitted model and supplies no probability. It can be used for earlier sessions.

Every reconstruction begins with an isolated $10,000 simulated balance. The logistic rule targets one long share at or above 65%, cash at or below 35% and otherwise leaves instructions unchanged. The technical rule targets one share above the mean of the previous three closes, cash otherwise. Eligible positive-volume closes supply an assumed one-cent spread. The paper engine waits until the next eligible tick, applies one basis point of adverse slippage plus $0.005 per share each side, and marks to bid. The simulation requests a scheduled exit starting ten minutes before close. There is no guaranteed fill. These assumptions are research scenarios. The replay does not write forecasts, portfolio ticks or broker messages.

## Timing limits

Technical overlays and patterns in both views are calculations on visible candles. No historical detector logs are claimed. Pattern markers use the latest availability of all contributing prior candles. Geometric annotations may span earlier candles once confirmation has occurred. Internal gaps suspend technical studies. Chart markers align to the first display timestamp at or after availability, so coarser bars can share several events. Event detail retains UTC timing. Missing sessions, labels and portfolio marks remain unavailable.
