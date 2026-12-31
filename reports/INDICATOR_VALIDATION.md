# Independent chart and indicator validation

Reviewed December 31, 2026. Seven offline tests passed in 1.967 seconds and Ruff passed for [test_tv_validation.py](../tests/test_tv_validation.py). The local archive checks used read-only access. The sample is a snapshot of a changing archive.

## Findings

| Requirement | Status | Evidence and limits |
| --- | --- | --- |
| Candle timing and aggregation | VERIFIED | Delayed constituents prevented a 15-minute candle from appearing prematurely. Conflicting simultaneous revisions raised an error. The earliest valid revision was retained. Four-hour buckets respected the March DST transition and shortened December 24 session. |
| Price and momentum studies | VERIFIED | Independent calculations checked all five fixed SMA and four EMA periods, sample-deviation Bollinger upper band, 40-bar regression endpoint, OBV, relative session levels, opening range, session VWAP and both ATR envelopes. Training series agreed with chart RSI, ATR, MACD, histogram, ADX, relative volume and realized volatility after converting units. VWAP and the opening range correctly withheld values over a missing opening bar. |
| Pattern and line causality | VERIFIED | Compared a prefix of 87 candles against a longer fixture whose future prices and volume were multiplied by five. All 40 selectable detectors, chart lines, earlier events, zones and triggered descriptions were invariant. This tests causality and alignment. It does not demonstrate every rare pattern triggered or that patterns predict returns. |
| Recorded ML probabilities | VERIFIED | In a local snapshot, all 65 intraday issues, three daily priors and two daily logistic issues reproduced with zero observed absolute probability error. Both logistic records had 14 inputs. December 30 remained excluded and December 31 eligible but unsettled. Two daily abstention records carried no predictions. |
| Replay and paper markers | VERIFIED | Sampled six December 30 steps including close and settlement. No forecast, ledger tick or outcome appeared before its respective clock. The final 47 labels appeared at settlement. The closing step held 77 received bars, 47 issues, 32 marks and zero settled labels. Settlement had 78 bars. Reconstructed 30-minute display retained all 54 five-minute probabilities on nine candles, with independent logit, fill anchor and equity checks. |
| Native Pine execution | NOT VERIFIED | Compared source formulas only. The ATR envelope now matches the overlay defaults of SMA 20 ± 2 ATR(14). The pane uses native DMI for ADX, whose initialization may differ from Python. TradingView compiler and native bar-by-bar execution remain separate checks. |

## Corrections confirmed

The December 28 14:45 UTC trend-channel reconstruction originally showed only the confirmation candle's receipt, even though earlier observations arrived on December 31. The displayed source time now uses the latest receipt in the prefix, including inputs for descriptive histories. Rechecking the archive returned December 31 05:06:49 UTC. This is conservative for a detector whose own window is shorter. A zero-volume lookback also no longer produces a positive volume confirmation. The chart ATR envelope previously centered on EMA 21 and now uses the Pine default.

## Archived inputs and scope

The read-only chart check generated and validated payloads for 390 one-minute, 1,635 five-minute, 545 fifteen-minute, 272 thirty-minute, 146 hourly, 41 four-hour, 331 daily and 68 weekly candles. Resolutions have different source histories. The observed five-minute span ran December 1–31, ending at 17:15 UTC in that snapshot. Chart payload validation does not imply a live connection, browser rendering verification, complete future availability or predictive performance. A single settled intraday session does not support an inference about skill.

Run from the repository root with the locked environment.

```sh
.venv/bin/python -m unittest discover -s tests -p test_tv_validation.py
.venv/bin/ruff check tests/test_tv_validation.py
```

For private replication, use the local market_research directory with `src.tv_data.chart_frame`, `src.tv_analysis.build_payload`, and `src.tv_chart.prepare` for each timeframe. Compare every non-abstention from `src.tv_ml.records` with `src.tv_ml.reconstruct`. For December 30, query `src.tv_replay.recorded` at zero-based indices 0, 14, 45, 76, 77 and 78 from `recorded_steps` using the full five-minute grid. Preserve original receipts and models.
