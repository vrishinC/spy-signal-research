# TradingView integration audit · December 31, 2026

The clean starting revision f109053 had a Streamlit research monitor, saved market observations from two read-only MCP gateways, separate immutable forecast and result files, a frozen daily registry, a price-only intraday model, a six-strategy SQLite paper book, historical research archives and a legacy Pine script. Existing charts lacked a common interactive time axis, point-in-time replay, per-stage timing and a full contribution inspector. The original 15-page workspace remains available. No frozen feature file, forecast or model was edited.

The dedicated feature/tradingview-live-visualization branch adds a locally served [Lightweight Charts](https://tradingview.github.io/lightweight-charts/docs) component using [synchronized panes](https://tradingview.github.io/lightweight-charts/docs/panes) and [Streamlit's component bridge](https://docs.streamlit.io/develop/api-reference/custom-components/st.components.v1.declare_component). It uses local licensed assets, notices and visible attribution. The native Pine implementation is independent. The optional webhook is isolated from the ledger.

| Area | Result | Evidence |
| --- | --- | --- |
| Audit and engineering waves | VERIFIED | Baseline 148 passes. Lead plus seven specialists, up to three specialists at once. Local registry and handoffs retained. |
| Reliability | FAILED | 99% processing target missed on both observed days. Saved issues remain immutable. See FORECAST_RELIABILITY.md. |
| Chart, aggregation and studies | VERIFIED | Eight resolutions. NYSE-aware buckets, earliest eligible receipt, history cache, regular hours. Fixed one-minute archive. See INDICATOR_VALIDATION.md. |
| Patterns | PARTIALLY IMPLEMENTED | 40 causal states tested. Heuristic thresholds, fitted context envelopes and one-bar descriptive statistics. No predictive validity established. |
| Forecast visualization and explanations | VERIFIED | Daily and intraday versions separated. Actual log odds and availability checks. Experimental display thresholds. See MODEL_FEATURE_AUDIT.md. |
| Options and correlations | PARTIALLY IMPLEMENTED | 30 stored contracts at review, insufficient aligned ATM inputs. ETF history and selected volatility series. Full historical chains, VVIX, futures, yields and dollar index are BLOCKED by absent data. |
| Processing stages | PARTIALLY IMPLEMENTED | 15 stage rows with measured worker and presentation timings where available. Bundled daily steps, absent calibrator and separate analytics are identified. |
| Portfolio and replay | VERIFIED | Existing $10,000 simulations and receipt-gated replay. Reconstructed paths never publish. See REPLAY_VALIDATION.md. |
| Pine | NOT VERIFIED | Offline formula comparison only. Native compiler, strategy fills and alerts require TradingView. |
| Webhook | PARTIALLY IMPLEMENTED | Local validation tests passed. No external ingress or delivery. |
| Evaluation | PARTIALLY IMPLEMENTED | Matched eligible cohorts and session weighting implemented. Prospective inference requires longer history. |
| Operations and UI | VERIFIED | 14 new pages, locally saved preferences, health and agent state. See VISUALIZATION_TEST_RESULTS.md. |

## File inventory

Modified pyproject.toml, src/research_dashboard.py, src/session_signals.py, src/operations.py, src/shadow.py and reports/REMAINING_WORK.md. Added .streamlit/config.toml, scripts/chart_history.py, src/tv_*.py, src/tv_frontend assets, tests/test_tv_*.py, tradingview/OptionsSignal_*.pine and tradingview/README.md. The nine guides cover integration, Pine, live data, replay, indicator definitions, webhook, execution, dashboard and troubleshooting. The seven reports include this audit, the four focused reports above, test results and remaining work. Private ledgers, logs, model artifacts, credentials, agent evidence and imported prices remain outside version control.
