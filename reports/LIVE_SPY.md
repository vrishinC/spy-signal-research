# Live SPY dashboard

Launch from the project directory:

```sh
source .venv/bin/activate
streamlit run dashboard.py -- --run runs/spy_optimization_001
```

The optimization dashboard opens with **Live SPY and latest daily forecast**.
Leave **Auto-refresh live SPY every 60 seconds** checked to poll while the page
is active. **Refresh SPY now** forces a fresh request. Uncheck auto-refresh to
pause requests. Switch **Live chart view** to **Daily candles + latest forecast**
to see the next-session marker. Historical model comparisons remain below.

Prices come from read-only NexusTrade `get_intraday_prices` and
`get_price_history` through the existing Codex-managed OAuth connection. The
server must have Codex CLI on PATH and its NexusTrade connection authenticated.
If authentication expires, reconnect using `codex mcp login nexustrade` and
refresh. The bridge does not extract credentials or start a model turn.

Intraday data supplies sampled closes and is drawn as a line, including extended
hours. NexusTrade can coarsen a requested five-minute series; the actual interval
is displayed. These are latest available prices, subject to provider delay.
Trade time, quote age, successful fetch time and last check are shown separately.
On errors the last valid quote remains visibly marked as cached. Closed exchanges
can legitimately return an unchanged trade across many refreshes.

The daily forecast is recomputed with the frozen `future_model.joblib` after
completed input sessions become available. NYSE holidays and early closes are
respected, with a five-minute settlement buffer. Partial-session observations
never enter model features. Missing sessions, future cached rows, stale daily
inputs, unavailable model features and expired targets stop current forecasts.
A saved model requiring options features waits for those inputs rather than
inventing them. No training, options-chain refresh or trading happens here.

For `spy_optimization_001`, the selected candidate is the frozen historical prior:
**P(up) = 53.7375%** for the next regular session's **open-to-close direction**.
This constant probability will not react to intraday price movement. The forecast
marker is placed at the last completed close for visibility, not as a price target.
A learned model explicitly chosen and refit in a separate experiment can replace
the prior; auto-refresh does not change the experimental selection.

Every distinct prediction is journaled under
`data/live_spy/<model-hash-prefix>/predictions.jsonl`, with model/input hashes,
feature and target dates, first issuance time, probabilities and prospective
eligibility. Repeated refreshes preserve the original issuance time. A forecast
first issued after the target opens, or using an input session closed before the
model freeze, is labeled research-only and excluded from prospective scoring.
This display is not evidence of improved trading performance.

The first real integration check on December 25, 2026 returned no feed errors:
last completed daily input December 24; next NYSE session December 28; last
available trade December 24 at 4:59 p.m. ET; actual sampled interval 15 minutes.
That initial forecast is research-only because December 24 closed before the
model freeze. Fully prospective inputs begin with subsequent completed sessions.
Receipts, the daily cache and current state are stored beside the journal. Saved
backtest artifacts are not modified. The data directory is already ignored.
