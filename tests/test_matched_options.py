import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
from direction_model import PRICE,demo_data
from src.feature_engineering import build

IV_COLUMNS=['atm_iv_30','put_call_skew_25d','iv_term_10_60','iv_change_5','iv_minus_realized']

class MatchedOptionsFeatureTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.prices,self.chain,_=demo_data(Path(self.tmp.name),n=420)
        self.config={'options_feature_columns':IV_COLUMNS,'option_lag_sessions':1,
                     'price_options_comparison':True,
                     'comparison_groups':['A_baseline','G_price_options','D_options']}

    def tearDown(self): self.tmp.cleanup()

    def test_options_arm_only_adds_whitelisted_features(self):
        frame,groups,_=build(self.prices,self.chain,config=self.config)
        expected=['options_'+c for c in IV_COLUMNS]
        self.assertEqual(groups['G_price_options'],PRICE+expected)
        self.assertEqual(groups['D_options'],expected)
        self.assertEqual(list(groups),self.config['comparison_groups'])
        self.assertFalse(any('volume' in c for c in groups['D_options']))
        self.assertGreater(len(frame),300)

    def test_options_lag_is_on_full_calendar_before_matching(self):
        raw,_,p=build(self.prices,self.chain,config={'options_feature_columns':IV_COLUMNS})
        chain=pd.read_csv(self.chain); missing=p.index[200]
        chain=chain.loc[pd.to_datetime(chain.date)!=missing];chain.to_csv(self.chain,index=False)
        delayed,_,_=build(self.prices,self.chain,config=self.config)
        self.assertIn(missing,delayed.index)  # yesterday's available option features
        self.assertNotIn(p.index[201],delayed.index)  # missing yesterday remains missing
        for col in IV_COLUMNS:
            self.assertAlmostEqual(delayed.loc[missing,'options_'+col],
                                   raw.loc[p.index[199],'options_'+col])
        # Missing-chain filtering must not change the next underlying target.
        self.assertEqual(delayed.loc[missing,'target_date'],p.index[201])

    def test_invalid_feature_lag_and_group_configs_fail(self):
        for change in [{'options_feature_columns':['invented_iv']},
                       {'options_feature_columns':[]},
                       {'option_lag_sessions':-1},{'option_lag_sessions':1.5},
                       {'comparison_groups':['G_price_options']},
                       {'comparison_groups':['A_baseline','unavailable']}]:
            with self.subTest(change=change),self.assertRaises(ValueError):
                build(self.prices,self.chain,config={**self.config,**change})

    def test_training_uses_fixed_holdout_and_matched_predictions(self):
        from src import train
        from src.correlation_analysis import analyze
        # Synthetic engineering test only, with an explicit future holdout boundary.
        frame,groups,p=build(self.prices,self.chain,config=self.config)
        boundary=p.index[350]
        model=train.candidates(42)['logistic']
        cfg={**self.config,'holdout_start_date':str(boundary.date()),'bootstrap_draws':20}
        out=Path(self.tmp.name)/'run'
        with patch('src.train.candidates',return_value={'logistic':model}), \
             patch('src.train.analyze',side_effect=lambda dev,cols,seed:analyze(dev,cols,seed,draws=10)):
            result=train.run(cfg,self.prices,self.chain,None,out,'synthetic_demo')
        pred=pd.read_csv(out/'holdout_predictions.csv',index_col=0,parse_dates=True)
        self.assertEqual(pred.index.min(),boundary)
        self.assertEqual(len(pred),len(frame.dropna(subset=['target']).loc[boundary:]))
        self.assertFalse(pred[['A_baseline','G_price_options','logistic_baseline',
                               'logistic_price_options']].isna().any().any())
        self.assertIn('price_options_vs_baseline_uncertainty',result)
        self.assertIn('logistic_price_options_vs_price_uncertainty',result)
        # With one fixed model family, the auxiliary pair must match the main pair.
        np.testing.assert_allclose(pred.A_baseline,pred.logistic_baseline)
        np.testing.assert_allclose(pred.G_price_options,pred.logistic_price_options)
