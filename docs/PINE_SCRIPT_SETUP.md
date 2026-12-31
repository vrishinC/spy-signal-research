# OptionsSignal on native TradingView

**PARTIALLY IMPLEMENTED — awaiting TradingView compilation verification.** The three source files are ready for private installation. The TradingView compiler, account entitlements, chart rendering, replay, emulator fills and live notifications have not been exercised. Nothing was published or activated.

## Install on an SPY chart

1. Sign in to [TradingView Supercharts](https://www.tradingview.com/chart/). Open Symbol Search in the upper left and select [AMEX:SPY, SPDR S&P 500 ETF Trust on NYSE Arca](https://www.tradingview.com/symbols/AMEX-SPY/).
2. Choose **Candles**, **5 minutes** and **Regular trading hours** in the chart session selector. Set the chart clock to New York. Check the feed status and any delay before interpreting timestamps. The scripts require standard AMEX:SPY bars. Their intraday calculations reject extended hours.
3. Open **Pine Editor** from the right toolbar. In the menu beside the script name select **Create new → Indicator**. Start with a new script to preserve existing work.
4. Select all template text and paste the complete [overlay file](../tradingview/OptionsSignal_Indicator.pine) starting with `//@version=6`. Omit Markdown fences.
5. Click **Save** or use the editor's Save shortcut. Give it a private name such as **OptionsSignal overlay 1.0.0**. Click **Add to chart**. Check for editor and runtime diagnostics. Keep the script private.
6. Repeat with **Create new → Indicator** for the [lower pane](../tradingview/OptionsSignal_Pane.pine). Use **Settings → Inputs → Panel** to choose RSI, MACD with histogram, ATR, ATR %, volume, relative volume, ADX, OBV or realized volatility %. Add another copy from **Indicators → My scripts** to compare studies on independent scales, subject to account limits.
7. Optionally repeat with **Create new → Strategy** and the [simulation file](../tradingview/OptionsSignal_Strategy.pine). Leave its execution properties unchanged and inspect **Strategy Report**. Do not connect any routing or execution service.
8. In the overlay's **Settings → Inputs**, choose averages, bands, levels, pattern families, colors and alert switches. **Style** controls individual plots. Keep EMA and RSI lengths synchronized across script copies when comparing them. Open **Data Window** and move the crosshair to inspect completed bars. The chart labels candles by open time. A 09:30 five-minute bar can first trigger at 09:35 ET.

TradingView documents the [editor](https://www.tradingview.com/support/solutions/43000763320-how-to-work-with-pine-editor/) and [new script, save and add workflow](https://www.tradingview.com/pine-script-docs/primer/first-indicator/).

## Read the chart

The plots use chart bars. Changing from 5 minutes to daily changes the period represented by each observation. Warm-up and the live, unconfirmed bar are left blank. All studies are technical references. A triangle or diamond records a **change** in technical state.

| Mark or study | Definition at default settings |
| --- | --- |
| Up triangle | EMA 9 above EMA 21 and RSI 14 above 50 |
| Down triangle | EMA 9 below EMA 21 and RSI 14 below 50 |
| Yellow diamond | Neither test holds after warm-up. The Data Window gives +1, −1 or 0 for every ready bar |
| Averages and envelopes | SMA 10/20/50/100/200, EMA 9/21/50/200, SMA 20 ± 2 sample standard deviations or ± 2 ATR |
| Session VWAP | HLC3 weighted by volume from the observed 09:30 open. Opening bar required. Intraday only |
| Rolling VWAP and relative volume | HLC3 weighted over 20 bars and volume divided by its 20-bar mean, current bar included |
| Previous levels | Prior completed daily high, low and close on intraday charts. All three daily series are offset one bar in the higher-timeframe request |
| Opening range | Default 09:30–10:00 ET. Only appears after consecutive full bars exactly cover the window. A missing opening bar or an incompatible interval suppresses it |
| Support and resistance | Lowest low and highest high of the preceding 40 bars, excluding the current candle |
| MACD and ATR | MACD 12/26 with 9-period signal, histogram as difference, ATR 14 in price units or percent of close |
| Other pane choices | Raw volume, ADX from native DMI 14/14, cumulative signed volume (OBV), or sample deviation of 20 simple returns as a percentage per chart period |

**Patterns.** The default 40-bar warm-up matches [the Python detectors](../src/chart_patterns.py). A breakout closes strictly above prior resistance. A breakdown closes below support. A failed break pierces the level and closes back through it. A flag requires a move exceeding 4% from 20 bars ago to 10 bars ago, followed by a narrower 10-close range with opposing normalized regression slope of magnitude below 0.003. Flag thresholds may yield very few intraday events.

Enable **Candle names** for doji, hammer, shooting star, bullish/bearish engulfing and inside/outside bars. **Swing geometry and trend lines** projects the latest two confirmed highs and lows. Three bars on either side confirm a pivot, with strict comparisons on the left and ties allowed on the right. Normalized slopes use a flat threshold of 1.5% divided by the lookback. Geometry covers ascending, descending and symmetrical triangles, bull/bear pennants, rising/falling wedges, trend channels and consolidation. No marker is shifted back to the pivot. Flags and geometry label their onset. Candles and breaks label each occurrence. Hover over the most recent 250 labeled bars for close time and relative volume. Pattern frequency, outcome statistics, model contributions and other Python detectors remain dashboard research.

The scripts follow TradingView's [confirmed-bar guidance](https://www.tradingview.com/pine-script-docs/concepts/repainting/), [offset higher-timeframe tuple convention](https://www.tradingview.com/pine-script-docs/concepts/other-timeframes-and-data/) and [regular-session behavior](https://www.tradingview.com/pine-script-docs/concepts/sessions/). Feed revisions, adjustment changes, missing bars and a changed starting history can still change results.

## Create research alerts

1. Leave replay. In overlay **Settings → Inputs → Alerts**, enable the desired event and set thresholds. Pattern alerts default off. Plot visibility and alert switches operate independently.
2. Click **Create alert** in the chart toolbar. Under **Condition** select **OptionsSignal | SPY technical research**, then choose the named condition. Select **Once Per Bar Close**, choose an expiration and personal notification method, and click **Create**. The overlay offers technical bullish, bearish and neutral transitions, both range breaks, pattern confirmation, both EMA crosses, both RSI extremes, relative volume and ATR percentage spikes. The default thresholds are RSI 70/30, relative volume 1.2× and ATR 0.3% of close.
3. For optional machine-readable notifications, first read [webhook setup](WEBHOOK_SETUP.md). Choose 5-minute regular SPY, enable **Enable research JSON (5m only)** and select **Any alert() function call** instead of a named text condition. The script emits the JSON body. Use the alert log to inspect it. Leave the webhook URL empty unless a separately approved, authenticated HTTPS relay is available. TradingView cannot directly reach the loopback inbox. Never expose Streamlit, put credentials in the message or attach a broker.
4. Check **Alerts → Log** after a qualifying realtime close. Recreate an alert after changing code, inputs, symbol or interval. TradingView preserves a [server-side snapshot](https://www.tradingview.com/pine-script-docs/concepts/alerts/) at creation.

JSON version 1.0.0 emits at most one message per event category per confirmed, realtime 5-minute bar. Categories are `breakout` (either direction), `ma_crossover`, `pattern_confirmation`, `rsi_threshold`, `volume_anomaly` and `volatility_event`. A close can produce several categories. Use the chart and named alerts for direction and pattern details. Timestamps are the bar close and alert generation instant in UTC. A delay over 120 seconds suppresses JSON. The receiver separately checks age on receipt. Webhooks flow out of TradingView. They cannot inject arbitrary Python predictions into Pine.

## Replay and simulation

Use the top toolbar's **Bar Replay**, select a historical starting bar with sufficient preceding warm-up, then **Play**, **Pause** or **Forward** one bar at a time. Choose a speed supported by the account. Inspect the close of each bar, including a pivot confirmation and the end of the opening range. Reselect an earlier start to repeat. Choose **Jump to real-time chart** or close the replay panel to finish. History depth depends on feed and account access. Existing server alerts still follow realtime data and new server alerts cannot be created in replay. See [TradingView Bar Replay](https://www.tradingview.com/support/solutions/43000474024-how-do-i-turn-bar-replay-on/). This replays chart calculations. Recorded forecasts and paper events belong in local replay.

The optional [strategy](../tradingview/OptionsSignal_Strategy.pine) uses the [TradingView broker emulator](https://www.tradingview.com/pine-script-docs/concepts/strategies/) on regular five-minute bars. It starts at $10,000 USD and can hold one long SPY share. A bullish close while flat requests entry. Losing bullish status or reaching ten minutes before the scheduled session end requests exit. No new entries are allowed during that cutoff. Decision circles mark the signal bar. Market fills normally occur at the next available bar open. Missing bars can delay fills, including overnight. Confirm the scheduled cutoff on a short session during native testing.

Each simulated side charges $0.005 per share plus eight adverse minimum ticks. This fixed proxy approximates one basis point plus a half-cent spread near $750 at a penny tick. It is a scenario assumption, with no observed quotes or depth. [Python's paper book](RISK_MANAGEMENT.md) instead uses later quotes, bid/ask, a latency requirement, price-dependent slippage, freshness and depth filters, exposure limits and loss halts. The native simulation excludes those controls, options, shorting, dividends and financing. Keep its report separate from Python portfolios and prospective evaluations.

## Verify the calculations

Run from the repository root with the locked environment.

```sh
.venv/bin/python -m unittest discover -s tests -p 'test_tv_pine*.py'
```

The tests use deterministic fixtures, compare a scalar transcription with [Python indicators](../src/technical_indicators.py) and patterns, check unchanged history after replacing future data, inspect shared Pine source blocks and render the JSON string template against the local validator. No Pine runtime is invoked.

A separate local read-only comparison used 1,251 split-adjusted Robinhood SPY daily rows dated 2022-01-03 through 2026-12-28, receipt prefix `aaae3465b57b91ba`. The same OHLCV values went into both Python paths. All 19 missing-value masks agreed, maximum absolute difference was below 5.68 × 10⁻¹³ and all nine pattern series matched. These covered RSI, ATR/close, MACD/close, histogram/close, SMA 20 and EMA 50 gaps, rolling VWAP, relative volume, Bollinger width, realized volatility, both range breaks, both failed breaks, both flags, doji, inside and outside bars. This checks formulas only. Native parity remains unverified.

For a native check, compare an authorized TradingView export or Data Window values against exactly the same chronological OHLCV history, session, initial bar, adjustments and interval. Match bar closes in UTC and daily observations by NYSE date. Check warm-up masks first. RSI and ATR use first-observation recursive smoothing to match pandas `adjust=False`. MACD and ATR are also available divided by close in the pane Data Window. Use rolling VWAP for Python's `vwap_20`. Divide realized volatility percent by 100. Python's OBV feature normalizes a 20-bar change, while the pane shows cumulative OBV. Native ADX seeding can differ. Compare threshold events separately, including exact equality and pivot ties. Record the source, chart settings, compiler diagnostics and observed discrepancies before claiming parity.

**ML boundary.** The daily shadow run `8bd47704fae044d9a12162bc51b17344` uses `logistic_price_rsi_breakout_flag_v1`. [Its training code](../src/shadow.py) combines [11 price and volume inputs](../direction_model.py) with RSI 14, range breakout and bull flag, then fits StandardScaler and logistic regression without a separate sigmoid calibrator. The features are conceptually derivable from daily OHLCV. Matching the frozen input history, feature cutoff, all standardized values and final probabilities in TradingView remains unverified. No coefficients or probability proxy were ported. The preserved [legacy Pine experiment](../tradingview/spy_intraday_forecast.pine) addresses a different intraday target.
