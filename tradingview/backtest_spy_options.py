"""Replay SPY indicator signals against next-bar opens of fixed-rule OCC contracts."""
import argparse
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
from pathlib import Path

import pandas as pd
import pandas_market_calendars as mcal

from backtest_spy_signals import BAR, BUY, SELL, probability, read_bars
from run_spy_holdout import FROZEN_MODEL_SHA256

SESSION = '2026-12-28'
EXPIRY = '261230'
MULTIPLIER = 100
SLIPPAGE_PER_SHARE = .02
FEE_PER_CONTRACT = .65


def plan_orders(prices, session, model):
    expected = pd.date_range(session.market_open, session.market_close, freq=BAR, inclusive='left')
    prices = prices.loc[(prices.index >= session.market_open) & (prices.index < session.market_close)]
    if not prices.index.equals(expected):
        raise ValueError('SPY regular-session bars are incomplete or off grid.')
    orders = []
    position = previous = None
    opening_sample = float(prices.iloc[0].close)
    for i, bar in enumerate(prices.iloc[:-1].itertuples()):
        fill_at = expected[i+1]
        minutes = (session.market_close-fill_at).total_seconds()/60
        p = probability(model, float(bar.close), opening_sample, minutes)
        buy = p >= BUY and (previous is None or previous < BUY)
        sell = p <= SELL and (previous is None or previous > SELL)
        previous = p
        new_right = 'C' if buy else 'P' if sell else None
        cutoff = i == len(expected)-2
        if position and (cutoff or (new_right and new_right != position[1])):
            orders.append({'side': 'SELL_TO_CLOSE', 'contract': position[0],
                           'time': fill_at.isoformat(), 'reason': 'scheduled_flatten' if cutoff else 'opposite_signal'})
            position = None
        if new_right and position is None and not cutoff:
            strike = int(Decimal(str(bar.close)).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
            contract = f'SPY{EXPIRY}{new_right}{strike*1000:08d}'
            orders.append({'side': 'BUY_TO_OPEN', 'contract': contract,
                           'time': fill_at.isoformat(), 'reason': 'buy_signal' if buy else 'sell_signal'})
            position = contract, new_right
    return orders


def score_orders(orders, directory):
    bars, fills, trades, missing = {}, [], [], []
    position = None
    for order in orders:
        symbol = order['contract']
        if symbol not in bars:
            path = directory / f'{symbol}.csv'
            bars[symbol] = read_bars(path) if path.is_file() else None
        data = bars[symbol]
        at = pd.Timestamp(order['time'])
        if data is None or at not in data.index:
            missing.append(order)
            continue
        price = float(data.loc[at, 'open'])
        buy = order['side'] == 'BUY_TO_OPEN'
        fill = price + SLIPPAGE_PER_SHARE if buy else price-SLIPPAGE_PER_SHARE
        if fill <= 0:
            missing.append({**order, 'reason': 'adverse slippage exceeds quoted opening premium'})
            continue
        fills.append({**order, 'reference_open': price, 'fill_price': fill, 'fee': FEE_PER_CONTRACT,
                      'slippage_dollars': SLIPPAGE_PER_SHARE*MULTIPLIER})
        if buy:
            position = fills[-1]
        elif position and position['contract'] == symbol:
            gross = MULTIPLIER*(price-position['reference_open'])
            net = MULTIPLIER*(fill-position['fill_price'])-2*FEE_PER_CONTRACT
            trades.append({'entry': position, 'exit': fills[-1], 'gross_pnl': gross, 'net_pnl': net})
            position = None
    if missing:
        return {'status': 'incomplete_option_opens', 'missing_opens': missing,
                'fills': [], 'trades': [], 'gross_pnl': None, 'net_pnl': None}
    return {'status': 'completed', 'missing_opens': [], 'fills': fills, 'trades': trades,
            'trade_count': len(trades), 'gross_pnl': sum(t['gross_pnl'] for t in trades),
            'net_pnl': sum(t['net_pnl'] for t in trades),
            'fees': len(fills)*FEE_PER_CONTRACT, 'slippage': len(fills)*SLIPPAGE_PER_SHARE*MULTIPLIER}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--spy-ohlc', type=Path, required=True)
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--option-dir', type=Path, required=True,
                        help='One actual five-minute OHLC CSV per OCC symbol, named <symbol>.csv')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    raw_model = args.model.read_bytes()
    if hashlib.sha256(raw_model).hexdigest() != FROZEN_MODEL_SHA256:
        parser.error('Frozen model digest mismatch.')
    model = json.loads(raw_model)
    session = mcal.get_calendar('NYSE').schedule(SESSION, SESSION).iloc[0]
    if pd.Timestamp.now(tz='UTC') < session.market_close:
        parser.error('The December 28 SPY regular session has not closed.')
    orders = plan_orders(read_bars(args.spy_ohlc), session, model)
    report = {'session': SESSION, 'strategy': 'one long contract, Dec 30 expiry, nearest whole-dollar strike at signal close',
              'buy_threshold': BUY, 'sell_threshold': SELL, 'slippage_dollars_per_contract_per_fill': SLIPPAGE_PER_SHARE*MULTIPLIER,
              'fees_dollars_per_contract_per_fill': FEE_PER_CONTRACT, 'orders': orders,
              'model_sha256': FROZEN_MODEL_SHA256,
              'spy_ohlc_sha256': hashlib.sha256(args.spy_ohlc.read_bytes()).hexdigest(),
              'option_ohlc_sha256': {symbol: hashlib.sha256(path.read_bytes()).hexdigest()
                                     for symbol in sorted({order['contract'] for order in orders})
                                     if (path := args.option_dir / f'{symbol}.csv').is_file()}}
    report.update(score_orders(orders, args.option_dir))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')
    print(json.dumps({key: value for key, value in report.items() if key not in ('trades', 'fills')}, indent=2))


if __name__ == '__main__':
    main()
