"""Download a completed SPY session's five-minute OHLC and score the frozen model."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
from urllib.parse import urlencode

import pandas as pd
import pandas_market_calendars as mcal

from backtest_spy_signals import BAR, BUY, SELL, TZ, backtest, read_bars

FROZEN_MODEL_SHA256 = 'd3b53032718b1b04ff6ab3622216e8cadd8be1141a3815cd6a7afc9365ee0a60'
SLIPPAGE_BPS = 1.0
FEE_PER_SHARE = 0.005


def session_ohlc(raw, session):
    chart = json.loads(raw)['chart']
    results = chart.get('result') or []
    if chart.get('error') or len(results) != 1:
        raise ValueError(f'Yahoo Finance did not return SPY candles: {chart.get("error")}')
    payload = results[0]
    meta = payload['meta']
    if (meta.get('symbol'), meta.get('dataGranularity')) != ('SPY', '5m'):
        raise ValueError('Unexpected symbol or bar interval from Yahoo Finance.')
    quotes = payload['indicators']['quote'][0]
    times = pd.to_datetime(payload['timestamp'], unit='s', utc=True)
    data = pd.DataFrame({col: quotes[col] for col in ('open', 'high', 'low', 'close')}, index=times)
    expected = pd.date_range(session.market_open, session.market_close, freq=BAR, inclusive='left')
    data = data.loc[(data.index >= session.market_open) & (data.index < session.market_close)].sort_index()
    if not data.index.equals(expected) or data.isna().any().any():
        raise ValueError(f'Yahoo Finance has not returned all {len(expected)} regular-session OHLC bars.')
    data.index.name = 'time'
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--date', required=True, help='NYSE session date in YYYY-MM-DD format')
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    day = pd.Timestamp(args.date)
    model_bytes = args.model.read_bytes()
    model_hash = hashlib.sha256(model_bytes).hexdigest()
    if model_hash != FROZEN_MODEL_SHA256:
        parser.error('The model does not match the previously frozen research artifact.')
    model = json.loads(model_bytes)
    if day <= pd.Timestamp(model['trained_through']):
        parser.error('The session must be later than the frozen model training cutoff.')
    calendar = mcal.get_calendar('NYSE').schedule(day, day)
    if len(calendar) != 1:
        parser.error('The requested date is not an NYSE session.')
    session = calendar.iloc[0]
    if pd.Timestamp.now(tz='UTC') < session.market_close:
        parser.error(f'The session closes at {session.market_close.tz_convert(TZ).isoformat()}.')
    query = urlencode({'interval': '5m', 'includePrePost': 'false',
                       'period1': int(session.market_open.timestamp()),
                       'period2': int(session.market_close.timestamp())})
    url = f'https://query1.finance.yahoo.com/v8/finance/chart/SPY?{query}'
    raw = subprocess.run(
        ['curl', '--fail', '--silent', '--show-error', '--max-time', '25',
         '--user-agent', 'Mozilla/5.0', url],
        capture_output=True, check=True,
    ).stdout
    bars = session_ohlc(raw, session)
    args.output.mkdir(parents=True, exist_ok=True)
    ohlc_path = args.output / 'spy_5m_ohlc.csv'
    ohlc_path.write_text(bars.to_csv())
    report = backtest(read_bars(ohlc_path), calendar, model, SLIPPAGE_BPS, FEE_PER_SHARE)
    (args.output / 'yahoo_receipt.json').write_bytes(raw)
    report.update({
        'source': 'Yahoo Finance SPY five-minute OHLC', 'source_url': url,
        'downloaded_at_utc': pd.Timestamp.now(tz='UTC').isoformat(),
        'session': args.date, 'bars': len(bars), 'trained_through': model['trained_through'],
        'model_sha256': model_hash, 'ohlc_sha256': hashlib.sha256(ohlc_path.read_bytes()).hexdigest(),
        'buy_threshold': BUY, 'sell_threshold': SELL,
        'slippage_bps_per_side': SLIPPAGE_BPS, 'fee_dollars_per_share_per_side': FEE_PER_SHARE,
        'execution_policy': 'Long/flat at next candle open, with scheduled exit at the final candle open.',
    })
    (args.output / 'backtest.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')
    print(json.dumps({k: v for k, v in report.items() if k not in ('signals', 'fills', 'trades')},
                     indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
