"""Prospective backtest of the frozen SPY 65/35 indicator from 5-minute OHLC CSV."""
import argparse
import hashlib
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pandas_market_calendars as mcal

BAR = pd.Timedelta(minutes=5)
TZ = 'America/New_York'
BUY, SELL = .65, .35


def completed_sessions(trained_through, as_of):
    first = pd.Timestamp(trained_through) + pd.Timedelta(days=1)
    end = pd.Timestamp(as_of.tz_convert(TZ).date())
    return mcal.get_calendar('NYSE').schedule(first, end).loc[
        lambda schedule: schedule.market_close <= as_of
    ]


def read_bars(path):
    frame = pd.read_csv(path)
    frame.columns = frame.columns.str.strip().str.lower()
    timestamp = next((col for col in ('time', 'timestamp', 'datetime') if col in frame), None)
    if timestamp is None or not {'open', 'high', 'low', 'close'}.issubset(frame):
        raise ValueError('CSV needs time, open, high, low, close. Time must label the start of each bar.')
    raw = frame[timestamp]
    if pd.api.types.is_numeric_dtype(raw):
        unit = 'ms' if raw.abs().median() >= 1e12 else 's'
        index = pd.to_datetime(raw, unit=unit, utc=True, errors='raise')
    else:
        values = raw.map(pd.Timestamp)
        if values.map(lambda value: pd.isna(value) or value.tzinfo is None).any():
            raise ValueError('Text timestamps must include a timezone offset. Unix timestamps are also accepted.')
        index = pd.to_datetime(raw, utc=True, format='mixed', errors='raise')
    frame = frame[['open', 'high', 'low', 'close']].apply(pd.to_numeric, errors='raise')
    frame.index = pd.DatetimeIndex(index)
    if frame.index.hasnans or frame.index.has_duplicates or not np.isfinite(frame).all().all():
        raise ValueError('Invalid or duplicate OHLC bars.')
    if ((frame <= 0).any(axis=1) | (frame.low > frame[['open', 'close', 'high']].min(axis=1))
            | (frame.high < frame[['open', 'close']].max(axis=1))).any():
        raise ValueError('Invalid OHLC price bounds.')
    return frame.sort_index()


def probability(model, price, opening_sample, minutes_left):
    signal = 100 * math.log(price / opening_sample) / math.sqrt(max(minutes_left, 5) / 390)
    log_odds = float(model['intercept']) + float(model['coefficient']) * signal
    return 1 / (1 + math.exp(-max(-35, min(35, log_odds))))


def backtest(frame, schedule, model, slippage_bps=1., fee_per_share=.005):
    if not (math.isfinite(slippage_bps) and 0 <= slippage_bps < 10_000
            and math.isfinite(fee_per_share) and fee_per_share >= 0):
        raise ValueError('Costs must be finite and nonnegative. Slippage must be below 10,000 bps.')
    slippage = slippage_bps / 10_000
    signals, fills, trades = [], [], []
    for day, session in schedule.iterrows():
        expected = pd.date_range(session.market_open, session.market_close, freq=BAR, inclusive='left')
        bars = frame.loc[(frame.index >= session.market_open) & (frame.index < session.market_close)]
        if not bars.index.equals(expected):
            missing = expected.difference(bars.index)
            raise ValueError(f'{day.date()}: incomplete or off-grid regular-session OHLC; {len(missing)} expected bars missing.')
        opening_sample = float(bars.iloc[0].close)
        entry = previous = None
        pending = None
        for index, bar in enumerate(bars.itertuples()):
            timestamp = bar.Index
            final_bar = index == len(bars)-1
            reason = 'scheduled_flatten' if final_bar and entry and pending != 'SELL' else 'signal'
            side = 'SELL' if final_bar and entry else pending
            if side and not (final_bar and side == 'BUY'):
                raw_price = float(bar.open)
                execution = raw_price * (1+slippage if side == 'BUY' else 1-slippage)
                record = {'timestamp': timestamp.isoformat(), 'side': side, 'reference_open': raw_price,
                          'fill_price_per_share': execution, 'fee_per_share': fee_per_share, 'reason': reason}
                fills.append(record)
                if side == 'BUY':
                    entry = record
                else:
                    gross = raw_price-entry['reference_open']
                    net = execution-entry['fill_price_per_share']-2*fee_per_share
                    trades.append({'entry': entry['timestamp'], 'exit': record['timestamp'],
                                   'gross_pnl_per_share': gross, 'net_pnl_per_share': net,
                                   'return_on_entry_cost': net/(entry['fill_price_per_share']+fee_per_share)})
                    entry = None
            pending = None
            if final_bar:
                continue  # The session outcome is known at the final bar's close.
            available = timestamp + BAR
            p = probability(model, float(bar.close), opening_sample,
                            (session.market_close-available).total_seconds()/60)
            buy = p >= BUY and (previous is None or previous < BUY)
            sell = p <= SELL and (previous is None or previous > SELL)
            previous = p
            if buy or sell:
                label = 'BUY' if buy else 'SELL'
                if buy and not entry and index + 1 < len(bars)-1:
                    pending = 'BUY'
                elif sell and entry:
                    pending = 'SELL'
                signals.append({'candle_start': timestamp.isoformat(), 'known_at': available.isoformat(),
                                'label': label, 'probability': p,
                                'next_open_fill_scheduled': pending is not None})
    return {
        'status': 'completed', 'sessions': len(schedule), 'signals': signals, 'fills': fills,
        'trades': trades, 'trade_count': len(trades),
        'gross_pnl_per_share': sum(trade['gross_pnl_per_share'] for trade in trades),
        'net_pnl_per_share': sum(trade['net_pnl_per_share'] for trade in trades),
        'fees_per_share': sum(fill['fee_per_share'] for fill in fills),
        'slippage_per_share': sum(abs(fill['fill_price_per_share']-fill['reference_open']) for fill in fills),
        'win_rate': sum(trade['net_pnl_per_share'] > 0 for trade in trades)/len(trades) if trades else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--ohlc', type=Path, help='SPY-only unadjusted five-minute OHLC, timestamped at bar start')
    parser.add_argument('--as-of', help='Timezone-aware cutoff. Defaults to now.')
    parser.add_argument('--slippage-bps', type=float, default=1.)
    parser.add_argument('--fee-per-share', type=float, default=.005)
    args = parser.parse_args()
    now = pd.Timestamp.now(tz='UTC')
    as_of = pd.Timestamp(args.as_of) if args.as_of else now
    if as_of.tzinfo is None or as_of > now:
        parser.error('--as-of must be timezone-aware and cannot be in the future.')
    raw_model = args.model.read_bytes()
    model = json.loads(raw_model)
    schedule = completed_sessions(model['trained_through'], as_of)
    receipt = {'as_of': as_of.isoformat(), 'model_sha256': hashlib.sha256(raw_model).hexdigest(),
               'trained_through': model['trained_through'], 'buy_threshold': BUY, 'sell_threshold': SELL,
               'slippage_bps_per_side': args.slippage_bps, 'fee_dollars_per_share_per_side': args.fee_per_share,
               'execution_policy': 'Long/flat; next bar open; scheduled flatten at final regular bar open.',
               'eligible_sessions': [str(day.date()) for day in schedule.index]}
    if schedule.empty:
        receipt['status'] = 'no_completed_unseen_sessions'
    elif args.ohlc is None:
        receipt['status'] = 'missing_five_minute_ohlc'
    else:
        receipt['ohlc_sha256'] = hashlib.sha256(args.ohlc.read_bytes()).hexdigest()
        receipt.update(backtest(read_bars(args.ohlc), schedule, model, args.slippage_bps, args.fee_per_share))
    print(json.dumps(receipt, indent=2, allow_nan=False))
    return 2 if receipt['status'] == 'missing_five_minute_ohlc' else 0


if __name__ == '__main__':
    raise SystemExit(main())
