import tempfile
import unittest
from pathlib import Path
import numpy as np
import pandas as pd
from direction_model import demo_data,read_prices
from src.feature_engineering import build
from src.technical_indicators import indicators
from src.market_regimes import regimes

class FeatureTests(unittest.TestCase):
    def test_price_only_and_alternative_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            prices,_,_=demo_data(Path(tmp),n=300)
            f,groups,p=build(prices,config={'target':'close_to_close'})
            date=f.index[100]; i=p.index.get_loc(date)
            self.assertAlmostEqual(f.loc[date,'next_return'],p.close.iloc[i+1]/p.close.iloc[i]-1)
            self.assertNotIn('D_options',groups)
            self.assertTrue(pd.isna(f.target.iloc[-1]))

    def test_indicators_and_regimes_are_causal(self):
        with tempfile.TemporaryDirectory() as tmp:
            prices,_,_=demo_data(Path(tmp),n=300); p=read_prices(prices)
            for function in [indicators,regimes]:
                a=function(p); changed=p.copy(); changed.iloc[200:,:4]*=1.2
                b=function(changed)
                pd.testing.assert_frame_equal(a.iloc[:200],b.iloc[:200])

    def test_rsi_monotonic_prices(self):
        c=np.arange(1.,101.)
        p=pd.DataFrame({'open':c,'close':c,'high':c+1,'low':c-.5,'volume':100.})
        self.assertAlmostEqual(indicators(p).rsi_14.iloc[-1],100)
