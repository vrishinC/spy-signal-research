# Forward feature and regime audit

The archived five-minute predictor in session_signals.score uses price_signal_v1, the log price change from the first completed five-minute close scaled by time remaining. It records no regime. The existing daily regime function expects daily observations. No archived issue was modified.

The new forward_features.build consumes UTC end-stamped, validated regular five-minute SPY prices. For genuine prospective inference supply the observation prefix and as_of cutoff. Every receipt must be at or after bar completion and no later than the cutoff. Without the cutoff this is a retrospective reconstruction only. Exponential and rolling calculations continue across regular-session boundaries, including overnight gaps. Session VWAP alone resets at the open and is withheld for incomplete session prefixes.

| Group | Fields and units |
| --- | --- |
| Core | Trailing fractional close changes over 1, 3, 6 and 12 completed bars |
| Trend | EMA 9, 21, 50, 200 fractional price gaps, five-bar fractional average slopes, signed 9/21 crossover, session HLC3 VWAP gap, ADX 14 and trend sign |
| Momentum | RSI 14, price-normalized MACD 12/26 and histogram with nine-bar signal, ten-bar return |
| Volume | Relative to trailing 20 mean, second difference divided by that mean, signed OBV flow over 20 bars normalized by volume, confirmation at 1.2 times mean |
| Volatility | ATR 14 over price, sample SD of 20 returns, Bollinger width divided by SMA 20, volatility ratios |
| Patterns | Confirmed flags, range breaks and failures in both directions, double extrema, higher highs, lower lows, trend reversal and distances to prior 40-bar boundaries. Existing pivots need three subsequent bars before confirmation. |

The trend state requires ADX at least 20 and agreement between EMA 9 versus EMA 21 and EMA 21 slope. Other warmed-up rows are sideways. High volatility means 20-bar SD exceeds the median of 78 preceding SD values. Expansion and contraction compare SD to its value 20 bars earlier with strict thresholds of 1.2 and 0.8. These are fixed descriptive conventions. Insufficient history yields missing states.

The December 1–30, 2026 archive contained 1,602 five-minute bars. All 42 fields were finite on 1,398 bars after warm-up. Trend counts were 477 bullish, 594 bearish and 505 sideways, with 26 insufficient. High and low volatility counts were 746 and 758. Expansion and contraction counts were 495 and 747. States overlap across dimensions. At December 30 close the reconstruction showed bullish trend, high volatility and expansion, with ADX 30.42, SD 1.36 times its lagged median and 1.57 times the preceding period. The counts describe correlated bars, not independent trading sessions.

Historical imports arrived later. Stored QQQ and VIX observations have daily resolution. Sparse static option snapshots and contract price histories cannot establish synchronized point-in-time fields for put-call activity, IV changes, skew, expected move or exposure. No verified matched five-minute coverage across these sessions for IWM, sector funds or Treasury yields was established. External groups are excluded from fitting and ablations until comparable receipt histories exist. See FORWARD_MODELS.md for the training agent's matched ablation design and results. No factor is promoted here.

Three targeted tests passed using unittest discovery on test_forward_features.py. They check future-price invariance across every column and regime, label exclusion, missing and late inputs, reset behavior and regime boundaries. Ruff passed.
