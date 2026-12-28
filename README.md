# SPY Signal Research

This repository contains a TradingView indicator and two prospective simulations using the frozen 65% BUY and 35% SELL thresholds. The indicator estimates the probability that SPY closes above its regular-session open. It uses the first completed five-minute bar, the current SPY price and the time left in the session.

Open `AMEX:SPY` on a standard five-minute chart and paste [the indicator](tradingview/spy_intraday_forecast.pine) into TradingView’s Pine Editor. The BUY and SELL labels require a confirmed candle. Optional SELL CALL and SELL PUT markers show exits for the indicator’s simulated positions. The published model retains the original coefficients and validation summary, with vendor replay bars removed.

## December 28, 2026 results

This was one session after the model’s December 24 training cutoff. All signal-driven simulated fills used the next five-minute candle’s recorded open as the price reference. Any remaining position exited at the final regular-session candle’s open.

| Simulation | Trades | Gross P&L | Net P&L |
| --- | ---: | ---: | ---: |
| SPY shares | 1 | −$0.4200 per share | −$0.5777 per share |
| SPY options | 2 | −$160.00 | −$170.60 |

The shares simulation charged one basis point of adverse slippage and $0.005 per share per fill. The options simulation used one contract per position and charged $2 of adverse slippage and a $0.65 fee per fill. It mapped BUY to a long call and SELL to a long put, with December 30 expiration and the nearest whole-dollar strike at the signal candle’s close. The put lost $166.30 net and the call lost $4.30 net. This is a single-session result.

## Run locally

Install the three dependencies with `python -m pip install -r requirements.txt`. The shares runner needs `curl`.

```sh
python tradingview/run_spy_holdout.py --date 2026-12-28 \
  --model models/spy_intraday_model.json --output results/2026-12-28
python tradingview/backtest_spy_options.py \
  --spy-ohlc results/2026-12-28/spy_5m_ohlc.csv \
  --model models/spy_intraday_model.json \
  --option-dir results/2026-12-28/options_ohlc \
  --output results/2026-12-28/options_backtest.json
```

The shares runner requests five-minute candles from Yahoo Finance, subject to the provider's intraday history window. For the options run, supply one actual OHLC CSV per required OCC symbol. The December 28 run used `SPY261230P00735000` and `SPY261230C00738000`. Files use `time,open,high,low,close`, with timezone-aware candle-start timestamps. The runner reports missing opens instead of calculating incomplete P&L. Raw vendor files are excluded from this repository.
