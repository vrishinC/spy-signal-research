# Data dictionary and feature definitions

Schema version 1. One underlying session per row. Daily input dates represent the
exchange session, not arbitrary UTC dates; the researcher must verify publication
and cutoff timestamps. The code cannot authenticate supplied vendor timestamps.

| Input | Required fields | Semantics |
|---|---|---|
| Prices | date, open, high, low, close, volume | Positive OHLC, valid high/low ordering, nonnegative volume, unique dates. Real training enforces the configured exchange calendar (default NYSE); optional study bounds detect missing boundary sessions. |
| Chain | date, expiration, strike, type, bid, ask, volume, iv, delta | One consistent snapshot/contract/session. Decimal IV, signed delta; SPY only in the legacy collector. |
| Optional chain | gamma, transaction_count | Used only when eligible contract coverage is complete for the measure; unsigned activity proxies. |
| VIX | observation_date,VIXCLS or date,vix | Reindexed to underlying dates and delayed one session; no forward fill. |
| Context | same price schema per configured symbol | Same-session returns, 20-session momentum, 60-session SPY return correlation. Verify each source's availability before cutoff. |

Primary target: `close[t+1]/open[t+1]-1 > 0`. Alternate classification target:
`close[t+1]/close[t]-1 > 0`. Zero returns are non-up. Latest feature row has an
unknown label. Labels are constructed before filtering missing-chain dates.

Price baseline: returns over 1/5/20 sessions; intraday close/open−1; opening gap;
high-low/open; 10/20-session return standard deviation; distance to 10/50-session
SMA; volume divided by trailing 20-session mean.

Technical features: RSI uses exponentially smoothed positive/negative close
changes (alpha 1/14, recursive pandas seed); MACD is EMA12−EMA26 normalized by
close; MACD histogram subtracts EMA9 of MACD. Bollinger z-score is (close−SMA20)
/divided by 20-session sample SD; band width is 4 SD/SMA20. True range is maximum
of high−low, |high−previous close| and |low−previous close|. ATR is an alpha-1/14
EW mean divided by close. ADX smooths directional movement differences after
normalizing by ATR. OBV flow is 20-session change in signed cumulative volume
normalized by 20-session volume. SMA/EMA gaps, five-session SMA slopes and ROC
use 10/20/50-session windows. Prices are normalized wherever appropriate.

Patterns: a swing requires three preceding and three following bars; its
confirmation date is pivot+3. Default lookback is 40, relative tolerance 1.5%.
Higher/lower highs/lows compare the latest confirmed same-side swings. Trendline
breaks extrapolate the latest pair of confirmed pivots. Double tops/bottoms need
similar pivots, an intervening opposite pivot and a current close through that
neckline. Head/shoulders need three same-side pivots, similar outer pivots, a
middle extreme exceeding tolerance, at least two intervening opposite pivots and
a neckline break; inversion mirrors conditions. Triangles and wedges compare
normalized high/low pivot slopes against tolerance/lookback. Flags require a
20-to-10-session pole exceeding 4%, a 10-session opposing slope below .3%/bar and
a consolidation range smaller than the pole. These are deliberately explicit
heuristics rather than established pattern labels. Range breaks compare close
to PRIOR-window high/low; failed breaks cross intraday and close back inside.
Retests require a recent breakout and low near resistance while closing above.
Distance, trend slopes, volume confirmation and age since latest confirmed pivot
provide numerical strength/timing measures. Per-pattern completion histories and
manual annotation validation are future work.

Options: base IV, skew, term and advanced activity features use one shared eligible-chain filter (7–90 DTE,
positive bid, noncrossed ask, relative spread <=50%, IV .001–5, finite signed delta −1 to 1 (calls >=0, puts <=0),
positive strike and finite nonnegative volume). Ratio/spread aggregation uses 20–60 DTE. ATM uses nearest
strike per type and nearest maturity to 30 days in 20–45 DTE. Skew is put − call
IV nearest ±.25 delta within .15 tolerance. Term spread uses nearest 10-day versus
60-day maturity buckets. IV minus realized subtracts annualized 20-session return
volatility. Imbalance is −tanh(log put/call ratio /2). Activity surprise compares
7–21 and 22–60 DTE volumes to PRIOR 20-session medians. Delta/gamma activity is
sum(greek×volume) when all eligible Greek values exist. Transaction counts are
summed only with complete eligible coverage. Neither signed delta×volume nor
unsigned volume identifies aggressor flow or dealer inventory. Open interest is
excluded until point-in-time publication is validated. Gamma/theta/vega cannot
be fabricated when unavailable; theta/vega are not yet modeled. Separate
moneyness-bucket and expiry-interpolated research remains deferred.

Regimes: 50-session SMA change over ten sessions above +1% is bullish, below −1%
bearish, otherwise sideways. High/low volatility compares trailing 20-session
return SD to its PRIOR 252-session median (minimum 60 observations). Initial
regime states are missing until sufficient history exists.

Storage manifests record columns, dtypes, missingness, dates, source hashes and
processing timestamp. They identify data; they do not verify exchange-calendar
completeness, original retrieval times, licenses or historical availability.

New strategy and benchmark CSVs use execution-session dates across the complete
evaluation window. Missing signals hold cash; classification outputs retain
feature dates and target_date. See REAL_DATA_READINESS.md for details.
