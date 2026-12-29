# Research report: synthetic engineering validation

A subsequent matched historical-options study is documented in [SPY_OPTIONS_MATCHED_001.md](SPY_OPTIONS_MATCHED_001.md); the results and original scope below are preserved.

A subsequent real-data price study is documented in [SPY_REAL_001.md](SPY_REAL_001.md).
The synthetic results below are retained as the original engineering evidence;
the integration blockers describe the initial state, before OAuth was repaired.

## Scope and evidence

The research question is whether daily chart, technical, options and contextual information adds out-of-sample directional information. No genuine historical prices or chains were retrieved. All numerical results below come from 1,250 fictional weekday sessions with a deliberately planted options/return relationship. They validate software behavior, not SPY forecasting performance. Weekdays are not an exchange calendar.

## Method

Labels use next-session open-to-close return, built before joins. After price warm-up there are 1,200 labeled feature rows, of which 240 are chronological holdout. Four expanding development folds use a one-observation purge and training-only preprocessing. Six feature groups each compare logistic regression, random forest, XGBoost and LightGBM with fixed conservative parameters. The development-selected group is D_options. Threshold selection uses development out-of-fold net returns only; model weights then refit every 21 holdout observations, with no holdout algorithm or threshold changes.

## Synthetic holdout results

| Group | Selected algorithm | Accuracy | ROC-AUC | Log loss |
|---|---|---:|---:|---:|
| A_baseline | logistic | 0.4917 | 0.4770 | 0.7055 |
| B_patterns | random_forest | 0.4417 | 0.4287 | 0.7143 |
| C_technical | xgboost | 0.4708 | 0.4729 | 0.7054 |
| D_options | logistic | 0.5625 | 0.5789 | 0.6893 |
| E_combined | xgboost | 0.5625 | 0.5266 | 0.6993 |
| F_regime_context | xgboost | 0.5625 | 0.5265 | 0.6996 |

Combined-minus-baseline log-loss difference: -0.0062; descriptive 95% moving-block interval [-0.0296, 0.0178]. The interval spans zero. Combining features did not establish incremental predictive power even within this synthetic demonstration.

Options-only outperforms some groups on this sample, consistent with the planted construction. Pattern-only performance is weak. Neither result tests whether chart patterns or options have persistent predictive power in markets. No parameter changes were made to force a preferred holdout result.

## Available outputs

`runs/quant_demo_v2` contains the complete run: Parquet snapshots and features, source fingerprints, frozen specifications, development-only correlations and bootstrap/BH diagnostics, holdout probabilities, calibration and classification metrics, long/cash and long/short simulation accounting, buy-and-hold comparison, fitted artifact, latest forecast and SHAP attribution. These are local ignored artifacts, not licensed market-data releases. SHAP effects reconstruct the selected logistic model in log-odds space.

## Integration evidence and blockers

- Codex configuration enables https://nexustrade.io/api/mcp and earlier OAuth login succeeded. No NexusTrade tools are exposed in this active conversation.
- A standalone MCP initialize request on this machine returned HTTP 401 without a separate credential. No API key is configured in the process. Account scopes and permissions were therefore not verified.
- Official SDK installed: nexustrade 5.11.1. Local introspection shows no lake namespace. Current public docs describe natural-language screening, while indexed older docs mention durable lake SQL. No supported bulk history path or live lake schema was verified.
- Thus lake.options_daily and lake.sec_daily_ohlc coverage, timestamps, fields and symbols remain unverified. No data was fabricated to fill this gap.
- No portfolio/backtest/optimization tool was invoked; no external ML signals were uploaded. Jobs may consume credits, and cost approval is required first. Live brokerage and orders are excluded.
- Resume in a fresh Codex session with NexusTrade tools loaded. Discover actual schemas and account entitlements, ask about costs, then acquire bounded historical batches or supply authorized exports. Never copy OAuth tokens from credential storage into project code.

## Scientific limitations and remaining work

- Exchange-calendar completeness, point-in-time availability, exact snapshot timing and price adjustment basis require independent data audit. Current manifests identify local inputs but cannot authenticate them.
- Pattern definitions are transparent heuristics. Manual annotated validation, minimum occurrence counts, sensitivity checks and independent market-regime replication remain required.
- Real QQQ/IWM/TLT/GLD/sector inputs were unavailable. The context adapter works with supplied aligned CSVs but F currently contains regimes without contextual securities.
- Open-interest publication timing, moneyness buckets, minimum per-contract coverage policies, theta/vega and full gamma coverage remain incomplete. Unsigned activity does not measure buying pressure or dealer inventory.
- Correlation p-values are approximate centered block-bootstrap diagnostics. BH adjustment does not correct repeated analyst search, data revisions or nonstationarity. Persistence across real market periods has not been established.
- No automated exhaustive feature-combination mining, neural network or ensemble was added. Such additions need validation evidence and sufficient data first.
- Simulation costs are proportional assumptions. Borrow/financing, market impact, taxes, dividends, contract selection and executable options fills remain outside scope. Buy-and-hold includes overnight exposure; intraday policies do not.
- The implementation is a tested research scaffold, not production validated software. Operational scheduling, monitoring, model/data version governance and independent review are still required.

## Sources consulted

- https://nexustrade.io/docs/api-reference/overview
- https://nexustrade.io/developers/python/query-market-data
- https://nexustrade.io/docs/api-reference/mcp-tools-utility
- https://nexustrade.io/docs/api-reference/mcp-tools-aurora
- https://nexustrade.io/developers/datasets/options_daily (indexed reference; live page not accessible through browsing)
- https://nexustrade.io/developers/datasets/sec_daily_ohlc (indexed reference; live page not accessible through browsing)
