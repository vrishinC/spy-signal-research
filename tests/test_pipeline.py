import tempfile
import unittest
from pathlib import Path
import numpy as np
import pandas as pd
from direction_model import (demo_data,read_prices,price_features,build_features,
                             proxy_returns,PRICE,CHAIN,VIX,holdout_predict,models)

class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.prices,self.chain,self.vix=demo_data(Path(self.tmp.name),n=300)
    def tearDown(self):
        self.tmp.cleanup()
    def test_target_alignment(self):
        p=read_prices(self.prices)
        f=price_features(p)
        i=100
        self.assertEqual(f.target_date.iloc[i],p.index[i+1])
        self.assertAlmostEqual(f.next_return.iloc[i],p.close.iloc[i+1]/p.open.iloc[i+1]-1)
        self.assertTrue(np.isnan(f.target.iloc[-1]))
    def test_future_prices_do_not_change_past_features(self):
        p=read_prices(self.prices)
        a=price_features(p)
        p.loc[p.index[200]:,"close"]*=1.2
        b=price_features(p)
        pd.testing.assert_frame_equal(a[PRICE].iloc[:200],b[PRICE].iloc[:200])
    def test_chain_future_not_in_past(self):
        a,_=build_features(self.prices,self.chain,self.vix)
        d=pd.read_csv(self.chain)
        d.loc[d.date >= str(a.index[100].date()),"iv"]*=1.3
        d.to_csv(self.chain,index=False)
        b,_=build_features(self.prices,self.chain,self.vix)
        pd.testing.assert_frame_equal(a[CHAIN+VIX].iloc[:100],b[CHAIN+VIX].iloc[:100])
    def test_missing_option_date_does_not_relabel(self):
        a,_=build_features(self.prices,self.chain,None)
        d=pd.read_csv(self.chain)
        date=str(a.index[100].date())
        d[d.date!=date].to_csv(self.chain,index=False)
        b,_=build_features(self.prices,self.chain,None)
        prior=a.index[99]
        self.assertEqual(a.loc[prior,"target_date"],b.loc[prior,"target_date"])
        self.assertAlmostEqual(a.loc[prior,"next_return"],b.loc[prior,"next_return"])
    def test_costs(self):
        pos,ret=proxy_returns(np.array([.6,.4,.5]),np.array([.01,-.01,.01]),2)
        np.testing.assert_array_equal(pos,[1,-1,0])
        np.testing.assert_allclose(ret,[.0096,.0096,0])
    def test_walk_forward_output(self):
        a,_=build_features(self.prices,self.chain,self.vix)
        f=a.dropna(subset=["target"])
        start=int(len(f)*.8)
        pred=holdout_predict(f,start,models()["logistic"],PRICE,21)
        self.assertEqual(len(pred),len(f)-start)
        self.assertTrue(np.all((pred>=0)&(pred<=1)))

if __name__=="__main__":
    unittest.main()
