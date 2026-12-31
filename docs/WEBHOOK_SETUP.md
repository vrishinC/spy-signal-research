# Local TradingView research inbox

The optional receiver accepts technical research events on loopback only. It stores a validated event locally and performs no trading. The existing Streamlit process stays separate. TradingView sends alerts outbound. This path cannot stream arbitrary Python predictions into a Pine chart.

## Local verification

From the checkout root with the Python environment active, run `python -m unittest tests.test_tv_webhook`. Synthetic requests pass through the HTTP handler on an in-memory socket pair with a controlled clock, including duplicate delivery after a new inbox instance. No external listener, TradingView login or alert is necessary.

To start a local receiver with a temporary private token, run the following in a dedicated terminal. Never place this token in Pine, the TradingView UI, a URL, a message body, screenshots or source control.

```sh
export OPTIONSSIGNAL_WEBHOOK_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
python -m src.tv_webhook
```

Stop it with Ctrl+C and run `unset OPTIONSSIGNAL_WEBHOOK_TOKEN`. The default route is `POST http://127.0.0.1:8765/research/tradingview`. Change the local port with `--port` if necessary. A trusted relay must add an Authorization bearer header containing the same random token. Generate and provision the value through an approved secret store for a persistent relay.

## Platform prerequisites

The [TradingView plan comparison](https://www.tradingview.com/pricing/) lists webhooks starting with Essential. Account entitlement was not verified. [TradingView's webhook configuration guide](https://www.tradingview.com/support/solutions/43000529348-how-to-configure-webhook-alerts/) requires two-factor authentication. It describes IPv4, HTTP ports 80 and 443, a three-second timeout, no arbitrary headers or signatures, and limited retries for certain server errors. Valid JSON triggers the JSON content type. Check delivery in the alert log.

TradingView cannot reach this loopback address. A separately authorized HTTPS relay on port 443 would need to verify the [TradingView TLS client certificate](https://www.tradingview.com/support/solutions/43000680459-webhook-authentication/), validate the issuing chain, validity period and organization, and restrict network sources to the current documented IP list. Confirm the client certificate during the initial TLS handshake. The certificate is shared by TradingView customers. A relay must restrict the intended alert route separately, strip any incoming authorization header, enforce size and rate limits, and inject its local credential only when forwarding to this dedicated inbox. Do not forward to Streamlit. No relay, public tunnel, certificate configuration or external alert was deployed or verified.

If an authorized relay exists, open a regular-session five-minute SPY chart, add [the overlay](../tradingview/OptionsSignal_Indicator.pine), activate **Enable research JSON**, select the desired event categories, and create an alert for **Any alert() function call**. Use the relay's approved HTTPS endpoint in the webhook notification field. The script emits JSON on confirmed realtime closes. The separate text alert conditions are unsuitable for this receiver.

## Event contract

This synthetic example demonstrates the schema. A replay today will fail the freshness check.

```json
{
  "event_id": "SPY-5-1764352800000-breakout",
  "symbol": "SPY",
  "timeframe": "5",
  "bar_timestamp": "2025-11-28T18:00:00Z",
  "alert_timestamp": "2025-11-28T18:00:01Z",
  "event_type": "breakout",
  "reference_price": 100.01,
  "indicator_version": "1.0.0"
}
```

Supported categories are `breakout`, `ma_crossover`, `pattern_confirmation`, `rsi_threshold`, `volume_anomaly` and `volatility_event`. The ID includes bar-close Unix milliseconds and the event type. The receiver requires exactly the eight keys, a positive finite price below 1,000,000, UTC Z times, a scheduled NYSE five-minute close, and bar close ≤ alert ≤ receipt. Alerts older than 120 seconds from the close are rejected, including delayed data feeds. Keep local time synchronized.

The process accepts at most 30 POST attempts per rolling minute and a 2,048-byte JSON body. It logs response codes only. Each accepted event commits to `data/market_research/tradingview/events.sqlite` before acknowledgment. Consumers can process this durable inbox separately. The local response is 202 for a new event, 200 for an identical retry in the freshness window, 409 for conflicting content under the same ID, 401 for missing relay authentication, 422 for an invalid or stale event, 429 at the limit and 503 on a database error. The global limit resets on restart. Event identity persists. End-to-end delivery latency remains unverified.
