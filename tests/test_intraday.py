import unittest

import pandas as pd

from src.intraday import current_prediction


class IntradayPredictionTests(unittest.TestCase):
    def setUp(self):
        self.model = {'coefficient': 2.85, 'intercept': -.16}
        self.opened = pd.Timestamp('2026-12-24T14:30:00Z')
        self.closed = pd.Timestamp('2026-12-24T18:00:00Z')
        self.now = self.opened + pd.Timedelta(hours=1)
        self.quote = {
            'last_at': self.now.isoformat(), 'last_price': 600.,
            'last_session': 'regular', 'interval': '5min',
            'bars': [{'time': self.opened.isoformat(), 'close': 600.}],
        }

    def predict(self, quote, now=None):
        return current_prediction(self.model, quote, now or self.now, (self.opened, self.closed))[0]

    def test_price_changes_reprice_same_session_forecast(self):
        down, unchanged, up = [self.predict(dict(self.quote, last_price=price))['probability_up']
                               for price in (597., 600., 603.)]
        self.assertLess(down, unchanged)
        self.assertLess(unchanged, up)

    def test_stale_extended_hours_or_wrong_interval_is_unavailable(self):
        stale = (self.now-pd.Timedelta(minutes=6)).isoformat()
        for changes in ({'last_at': stale}, {'last_session': 'pre'}, {'interval': '15min'}, {'bars': []}):
            with self.subTest(changes=changes):
                self.assertIsNone(self.predict(dict(self.quote, **changes)))
        self.assertIsNone(self.predict(self.quote, self.closed))
        self.assertIsNone(self.predict(self.quote, self.opened+pd.Timedelta(minutes=4)))
