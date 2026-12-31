# Troubleshooting

* **No dashboard** — From the managed checkout run `make status`, then `make dashboard`. If the registered process is unresponsive, use `.venv/bin/python -m scripts.services restart dashboard`. Reload the browser. Do not launch another collector.
* **Missing intervals** — Inspect System Health and the last heartbeat. Keep this Mac powered, logged in and open during the market session. An idle-sleep assertion cannot prevent lid closure, forced sleep or shutdown. Wake is configured for 08:30 ET weekdays on this Eastern-time installation. Verify after travel or a clock change. Unknown causes stay unknown without evidence.
* **Chart looks empty** — Check time range, resolution, symbol, study warm-up and saved bar receipts. The daily series can lag while intraday data is current. Reset zoom and inspect the last timestamp.
* **Missing prediction** — Check the selected scope, model version and filters, eligibility and forecast timeline. Never patch an issue timestamp to fill a gap.
* **Blank option metrics or AUC** — Quotes must align, and classification metrics need sufficient settled outcomes and classes. Check the reported horizon and session count.
* **Model validation error** — Preserve the original registry, dependency pins and source hashes. Do not bypass checks or replace the frozen model to force a display.
* **Pine or alerts** — See [native setup](PINE_SCRIPT_SETUP.md) and [local receiver requirements](WEBHOOK_SETUP.md). Keep port 8501 private.
