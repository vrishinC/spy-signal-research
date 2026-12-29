import unittest

import pandas as pd

from src.live_dashboard import live_chart


class LiveIndicatorTests(unittest.TestCase):
    def test_completed_bars_and_live_forecast_share_price_timeline(self):
        now = pd.Timestamp('2026-12-24T14:42:00Z')
        state = {
            'regular_session': ['2026-12-24T14:30:00Z', '2026-12-24T18:00:00Z'],
            'intraday': {
                'interval': '5min', 'last_at': now.isoformat(), 'last_price': 101.5,
                'bars': [
                    {'time': '2026-12-24T14:25:00Z', 'close': 99.},
                    {'time': '2026-12-24T14:30:00Z', 'close': 100.},
                    {'time': '2026-12-24T14:35:00Z', 'close': 101.},
                    {'time': '2026-12-24T14:40:00Z', 'close': 102.},
                ],
            },
        }
        latest = {'as_of': now.isoformat(), 'price': 101.5, 'probability_up': .8}
        chart = live_chart(state, 'Intraday prices', latest, now=now,
                           model={'coefficient': 2., 'intercept': 0.})
        price, indicator, price_dot, forecast_dot = chart.data
        self.assertEqual(list(price.y), [99., 100., 101., 101.5])
        self.assertEqual(list(pd.to_datetime(indicator.x, utc=True)), [
            pd.Timestamp('2026-12-24T14:35:00Z'),
            pd.Timestamp('2026-12-24T14:40:00Z'), now,
        ])
        self.assertEqual(indicator.y[-1], .8)
        self.assertEqual(price_dot.x[0], forecast_dot.x[0])
        self.assertEqual(chart.layout.xaxis.matches, 'x2')
