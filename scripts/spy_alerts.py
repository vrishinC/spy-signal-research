"""Read only published SPY research events. Keep delivery state outside the collector."""
import datetime as dt
import json
import os
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

DATA = Path(__file__).resolve().parents[1] / 'data' / 'market_research'
STATE = Path(__file__).resolve().parent / '.spy-alerts-seen.json'


def events(root):
    result = {}
    for path in sorted((root / 'forecasts').glob('*.json')):
        f = json.loads(path.read_text())
        if f['status'] == 'research_only' and f['prospective_eligible']:
            result['forecast-' + f['target_date']] = (
                f"SPY forecast for {f['target_date']} • Up {f['probability_up']:.2%}, "
                f"down or flat {f['probability_down_or_flat']:.2%} • {f['model']}"
            )
    orders = json.loads((root / 'latest.json').read_text())['simulation']['orders']
    entry = None
    for order in orders:
        if order['mode'] != 'SIMULATED' or order['symbol'] != 'SPY':
            continue
        side = order['side']
        label = {'BUY': 'opened', 'SELL': 'closed'}[side]
        when = dt.datetime.fromisoformat(order['time']).astimezone(ZoneInfo('America/New_York'))
        message = (f"SIMULATED SPY {label} • {when:%Y-%m-%d %H:%M %Z} • "
                   f"{order['shares']} share(s) at ${order['price']:.2f}")
        if side == 'BUY':
            entry = order
        elif entry is not None:
            net = ((order['price'] - entry['price']) * order['shares']
                   - entry['fee'] - order['fee'])
            message += f" • Net P&L ${net:+.2f}"
            entry = None
        result[side + '-' + order['time']] = message
    return result


def main():
    found = events(DATA)
    init = sys.argv[1:] == ['--initialize']
    if init and STATE.exists():
        raise SystemExit('Already initialized')
    seen = set() if init else set(json.loads(STATE.read_text()))
    pending = {k: v for k, v in found.items() if k not in seen}
    if init or sys.argv[1:2] == ['--ack']:
        seen.update(found if init else set(sys.argv[2:]).intersection(found))
        temp = STATE.with_suffix('.tmp')
        temp.write_text(json.dumps(sorted(seen)))
        os.replace(temp, STATE)
    else:
        print(json.dumps(pending, ensure_ascii=False))


if __name__ == '__main__':
    main()
