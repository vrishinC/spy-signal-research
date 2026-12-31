# TradingView chart integration

The Streamlit dashboard serves TradingView Lightweight Charts™ **5.4.0** from `src/tv_frontend/`. This is a local chart of data supplied by Python. It requires no TradingView account, CDN, npm installation or broker access. There is no connection from the chart to TradingView.com for market data, Pine or orders.

## Use the chart

Drag to pan. Scroll, pinch or use + and − to zoom. Drag a scale to change it or a pane separator to resize. Focus the chart and use the arrow keys to pan or Home to reset. Reset restores the latest bars and automatic price scales. Expand requests browser full screen and falls back to a taller chart if unavailable. CSV exports visible timestamps in UTC with OHLCV and indicators. PNG captures the chart and annotations. Browser settings can restrict downloads.

Hover to inspect candle and indicator values. ET follows New York daylight saving time. Session boundaries use New York dates even when labels show UTC. Click an event or use **Inspect events** for keyboard access and overlapping symbols. The event description includes its source timestamp. Up and down triangles are directional forecasts, diamonds are neutral, gray dots indicate abstentions, and stars identify patterns. B and S denote simulated fills, squares denote decisions, and O and C denote market boundaries. Only supplied categories appear in the legend.

## Python integration

Pass a JSON-compatible dictionary to `src.tv_chart.render(payload, key=...)`. Use a stable Streamlit key per widget and a stable `id` for each chart view. The return value is a selected string ID in the current event list or None. The caller controls data provenance, labels, cutoffs, date filters, session calendars and forecast eligibility. Do not send future candles, outcomes, indicators or events to the browser in replay.

- Supply `candles` in strictly increasing UTC epoch seconds at bar **end**. Provide open, high, low, close and optional volume. Set `volume` true for a separate pane. Include `symbol`, `timeframe`, `timezone` (America/New_York or UTC) and `height` for the plot. Increment `reset` to return to the latest bars.
- `lines` have name, color, kind (line, histogram or area), pane and ordered data. Use pane `price` for overlays. Other pane names group related series. Use points with time and optional value. A missing value stays blank in CSV and the readout. Probability panes use discrete dots or histograms to avoid interpolating missed forecasts. Optional `probabilityBand` has low and high in the plotted units. Abstention markers add vertical shading in these panes. Conventional technical lines may connect separated observations.
- Each event has a unique id, availability time in UTC seconds, kind, name and detail. The bridge rounds fractional availability **up** for alignment, retains the supplied timestamp and anchors to the first displayed bar ending at or after it. Events beyond the latest bar get whitespace until a later candle can host them. No price is imputed. Filter events to the requested date range upstream.
- Each zone uses start and end on chart timestamps, high, low, label and color. Optional endHigh and endLow draw sloped edges. Include confirmation time in the label and only send confirmed zones. Dense labels may be suppressed. Inspect individual confirmations through the event selector.

The [Streamlit v1 component](https://docs.streamlit.io/develop/concepts/custom-components/components-v1/intro) accepts same-origin parent messages. The chart uses [shared panes](https://tradingview.github.io/lightweight-charts/docs/panes), [series updates](https://tradingview.github.io/lightweight-charts/docs/api/interfaces/ISeriesApi#update) and [chart screenshots](https://tradingview.github.io/lightweight-charts/docs/api/interfaces/IChartApi#takescreenshot). Python sends a snapshot on reruns. The frontend applies appended bars and latest-bar corrections incrementally. Historical revisions and rewinds replace affected series. Changing the chart identity or pane configuration rebuilds the chart. A panned view follows its central timestamp where possible. The latest view follows advancing bars.

## Upstream distribution and verification

TradingView Lightweight Charts™
Copyright (с) 2025 TradingView, Inc. [https://www.tradingview.com/](https://www.tradingview.com/)

The unmodified standalone production script comes from the [5.4.0 npm archive](https://registry.npmjs.org/lightweight-charts/-/lightweight-charts-5.4.0.tgz), verified against the npm SHA-512 integrity value. Keep the Apache-2.0 LICENSE, [tagged NOTICE](https://github.com/tradingview/lightweight-charts/blob/v5.4.0/NOTICE), [fancy-canvas MIT license](https://github.com/tradingview/fancy-canvas/blob/master/LICENSE), embedded copyright, chart logo and visible attribution link together. The NOTICE carries 2025 and the JS banner carries 2026. See the [official installation and attribution instructions](https://tradingview.github.io/lightweight-charts/docs#license-and-attribution).

Run `.venv/bin/python -m unittest discover -s tests -p 'test_tv_chart*.py'` from the repository. Node is optional for the frontend logic test. AppTest checks the Streamlit handoff only. Verify visual behavior, downloads and full screen in the target browser.
