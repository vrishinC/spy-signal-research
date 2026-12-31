# Indicator definitions

A period counts completed bars on the selected timeframe. Warm-up values remain missing. Eastern exchange sessions determine open and close. Intraday aggregations start at the open and truncate the final bucket to the scheduled close. Daily and weekly chart series use saved NexusTrade sessions. Weekly bars require the complete exchange week.

SMA is the arithmetic mean. EMA uses span n, adjusts no past weights and requires n bars. Custom averages support 2–250 bars. Bollinger bands use the sample standard deviation. ATR bands use SMA 20. Opening levels require all of the first 30 minutes and a resolution at most 30 minutes. Previous levels require a complete preceding session. VWAP uses typical price on the selected bars and resets each session. Higher-resolution VWAP can differ from a five-minute calculation. Raw OBV is cumulative from the beginning of the loaded history. The chart reverses training normalization of MACD and ATR by multiplying by close. Realized volatility is per bar.

| Study | Parameters |
| --- | --- |
| RSI | Wilder α 1/14 |
| MACD | EMA 12, 26, signal 9 |
| MACD histogram | 12, 26, 9 |
| ATR | Wilder α 1/14 |
| ADX | 14 + 14 |
| OBV | signed volume from first bar |
| Realized volatility | 20 bars, % per bar |
| Relative volume | 20 bars, × mean |
| VWAP | HLC3, session reset |
| Bollinger Bands | SMA 20 ± 2 sample SD |
| ATR bands | SMA 20 ± 2 ATR(14) |
| Trend line | 40-bar regression endpoint |
| Price channel | 20 bars |
| Support | prior 40 bars |
| Resistance | prior 40 bars |

The daily candidate uses RSI, normalized price and moving-average features, realized volatility, relative volume, range breakout and bull flag features. Chart values depend on history and timeframe. The [model audit](../reports/MODEL_FEATURE_AUDIT.md) documents exact attribution. The five-minute score uses only a time-scaled log price change.

## Detector rules

The first 40 observations are warm-up. Chart events use rising edges of binary states. The input must include the full right-side pivot confirmation. Context shading ends on the confirming candle and is drawn only after detection. Statistical summaries include only earlier matured onsets. No stop level is inferred. The following table uses the same rules displayed by the inspector.

| Pattern | Rule |
| --- | --- |
| bull_flag | 10-bar pole above +4%, then a tighter 10-close range and normalized slope between −0.003 and 0. |
| bear_flag | 10-bar pole below −4%, then a tighter 10-close range and normalized slope between 0 and 0.003. |
| bullish_pennant | Symmetrical triangle after a 10-bar rise greater than 4%, measured 10 bars ago. |
| bearish_pennant | Symmetrical triangle after a 10-bar decline greater than 4%, measured 10 bars ago. |
| ascending_triangle | Flat highs and materially rising lows. |
| descending_triangle | Materially falling highs and flat lows. |
| symmetrical_triangle | Materially falling highs and rising lows. |
| consolidation | 40-bar high divided by low is below 1.03. |
| trend_channel | High and low slopes have matching signs and differ by less than 0.000375. |
| double_top | Two or three confirmed extrema within 1.5% of the first, separated by opposite pivots with a closing break of the intervening neckline. |
| double_bottom | Two or three confirmed extrema within 1.5% of the first, separated by opposite pivots with a closing break of the intervening neckline. |
| triple_top | Two or three confirmed extrema within 1.5% of the first, separated by opposite pivots with a closing break of the intervening neckline. |
| triple_bottom | Two or three confirmed extrema within 1.5% of the first, separated by opposite pivots with a closing break of the intervening neckline. |
| head_shoulders | Three confirmed extrema. Outside pair within 1.5%, middle beyond both by 1.5%, at least two opposite pivots and a closing neckline break. |
| inverse_head_shoulders | Three confirmed extrema. Outside pair within 1.5%, middle beyond both by 1.5%, at least two opposite pivots and a closing neckline break. |
| rising_wedge | Both slopes rise materially and lows rise faster. |
| falling_wedge | Both slopes fall materially and highs fall faster. |
| range_breakout | Close above the previous 40-bar high. |
| range_breakdown | Close below the previous 40-bar low. |
| failed_breakout | High breaks the prior 40-bar high and close finishes below that level. |
| failed_breakdown | Low breaks the prior 40-bar low and close finishes above that level. |
| support_retest | Within five bars of a breakout, low returns within 1.5% of broken resistance and close holds it. |
| resistance_retest | Within five bars of a breakdown, high returns within 1.5% of broken support and close stays beneath it. |
| higher_highs | Last two confirmed pivots form higher highs. |
| lower_highs | Last two confirmed pivots form lower highs. |
| higher_lows | Last two confirmed pivots form higher lows. |
| lower_lows | Last two confirmed pivots form lower lows. |
| trend_reversal | Product of the preceding 30-bar and most recent 10-bar return is below −0.000225. |
| trendline_break_up | Close clears the line extrapolated through the last two confirmed highs (up) or lows (down). |
| trendline_break_down | Close clears the line extrapolated through the last two confirmed highs (up) or lows (down). |
| gap_continuation | Open minus prior close and close minus open have matching nonzero signs. Includes adjacent intraday bars. |
| gap_reversal | Open minus prior close and close minus open have opposite signs. Includes adjacent intraday bars. |
| doji | Body at most 10% of positive range. |
| hammer | Nonzero body, lower wick at least twice body, upper wick at most one body. |
| shooting_star | Nonzero body, upper wick at least twice body, lower wick at most one body. |
| bullish_engulfing | Up body contains the preceding down body. |
| bearish_engulfing | Down body contains the preceding up body. |
| inside_bar | High lower and low higher than previous bar. |
| outside_bar | High higher and low lower than previous bar. |
| cup_handle | Four 10-close sections. Rims within 1.5%, trough over 3% lower, handle in upper half under rim, close above both rims. |
