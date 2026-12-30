import unittest

import numpy as np
import pandas as pd
import pandas_market_calendars as mcal

from src.chart_patterns import PatternConfig, patterns
from src.pattern_research import events, study
from src.technical_indicators import completed_bars, indicators


def candles(close, index):
    return pd.DataFrame(dict(open=close, close=close, high=close+1, low=close-1,
                             volume=1000.), index=index)


class DetectorTests(unittest.TestCase):
    def test_reproduced_negative_index_for_both_flags(self):
        for direction, flag in [(1, "bull_flag"), (-1, "bear_flag")]:
            p = candles(100-direction*np.arange(40)*.1, pd.RangeIndex(40))
            p.iloc[20:, :4] *= 1-.15*direction
            for w in (10, 15):
                f = patterns(p, PatternConfig(w))
                self.assertTrue(f[flag].iloc[:20].isna().all())
                self.assertTrue(f[flag].iloc[20:].notna().all())

    def test_all_features_are_invariant_to_future_bars(self):
        p = candles(100+np.sin(np.arange(155)/3)*4, pd.bdate_range("2021-01-01", periods=155))
        q = p.copy()
        q.iloc[125:] *= 3
        for w in [10, 15, 20, 30, 40, 50, 100]:
            with self.subTest(lookback=w):
                cfg = PatternConfig(w)
                expected = patterns(p, cfg).iloc[:125]
                pd.testing.assert_frame_equal(expected, patterns(q, cfg).iloc[:125])
                pd.testing.assert_frame_equal(expected, patterns(p.iloc[:125], cfg))
        pd.testing.assert_frame_equal(indicators(p).iloc[:125], indicators(q).iloc[:125])

    def test_first_confirmation_and_no_label_for_last_day(self):
        p = candles(np.full(70, 100.), pd.RangeIndex(70))
        p.iloc[50:53, :4] += np.array([[5], [10], [15]])
        p.iloc[-1, :4] += 20
        flags, _ = events(patterns(p))
        self.assertEqual(list(p.index[flags.range_breakout]), [50, 69])
        result = study(p, (40,))
        row = result[(result.pattern == "range_breakout") & (result.group == "all")].iloc[0]
        self.assertEqual(row.n, 1)
        self.assertTrue(np.isnan(row.bonferroni))

    def test_early_close_week_and_incomplete_buckets(self):
        days = mcal.get_calendar("NYSE").schedule("2025-11-24", "2025-11-28")
        ends = pd.DatetimeIndex([end for row in days.itertuples()
                                for end in pd.date_range(row.market_open, row.market_close,
                                                         freq="5min", inclusive="right")])
        p = candles(100., ends)
        for interval, count in [("5min", 276), ("15min", 92), ("30min", 46),
                                ("1h", 25), ("daily", 4), ("weekly", 1)]:
            bars = completed_bars(p, interval, ends[-1])
            self.assertEqual(len(bars), count)
            self.assertEqual(bars.index[-1], ends[-1])
            self.assertEqual(bars.volume.sum(), p.volume.sum())
        self.assertTrue(completed_bars(p, "weekly", ends[-2]).empty)
        self.assertTrue(completed_bars(p.iloc[1:], "weekly", ends[-1]).empty)
        with self.assertRaises(ValueError):
            completed_bars(p.drop(ends[2]), "1h", ends[-1])
