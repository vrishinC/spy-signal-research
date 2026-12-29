import unittest
import numpy as np
import pandas as pd
from src.chart_patterns import patterns,PatternConfig

class PatternTests(unittest.TestCase):
    def fixture(self):
        c=100+np.sin(np.arange(150)/4)*4+np.arange(150)*.03
        return pd.DataFrame({'open':c,'high':c+1,'low':c-1,'close':c,'volume':1000.},index=pd.bdate_range('2020-01-01',periods=150))

    def test_future_does_not_change_confirmed_patterns(self):
        p=self.fixture(); a=patterns(p); p.iloc[100:,:4]*=1.5; b=patterns(p)
        pd.testing.assert_frame_equal(a.iloc[:100],b.iloc[:100])

    def test_prefix_recomputation_matches_full_history(self):
        p=self.fixture(); full=patterns(p)
        for stop in [45,60,90,120]:
            pd.testing.assert_frame_equal(full.iloc[:stop],patterns(p.iloc[:stop]))

    def test_pivot_not_visible_before_confirmation(self):
        p=self.fixture(); p.iloc[70,p.columns.get_loc('high')]=150
        a=patterns(p,PatternConfig(40,3))
        self.assertNotAlmostEqual(a.last_swing_high.iloc[72],150/p.close.iloc[72]-1)
        self.assertAlmostEqual(a.last_swing_high.iloc[73],150/p.close.iloc[73]-1)
