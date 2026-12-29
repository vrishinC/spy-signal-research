import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pandas_market_calendars as mcal
from scipy.special import expit, logit
from sklearn.metrics import log_loss

from direction_model import demo_data
from src.optimize import (settings, fit_sigmoid, nested_walk_forward,
                          fit_variants, predict_bundle, prior_bundle, run)


def small_config():
    return {'optimization': dict(outer_splits=2, outer_test_rows=42, inner_splits=2,
             inner_test_rows=28, calibration_rows=42, calibration_folds=2,
             refit_rows=21, min_base_rows=50, bootstrap_draws=20,
             logistic_C=[.1], boosting_depths=[1], boosting_trees=8, boosting_min_child=10)}


def fixture(n=340):
    rng=np.random.default_rng(49); dates=pd.bdate_range('2018-01-01',periods=n)
    x=rng.normal(size=n); z=rng.normal(size=n)
    y=(rng.random(n)<expit(.3*x+.2*z)).astype(float)
    f=pd.DataFrame({'x':x,'option':z,'target':y,'target_date':dates+pd.offsets.BDay(1),
                    'next_return':np.where(y,.01,-.01)},index=dates)
    return f,{'A_baseline':['x'],'G_price_options':['x','option']}


class OptimizationTests(unittest.TestCase):
    def test_sigmoid_improves_overconfident_fixture_out_of_sample(self):
        rng=np.random.default_rng(7); x=rng.normal(size=2000)
        raw=expit(2*x+1); y=(rng.random(len(x))<expit(.3*x+.1)).astype(int)
        cal=fit_sigmoid(raw[:1000],y[:1000])
        predicted=expit(cal['slope']*logit(raw[1000:])+cal['intercept'])
        self.assertGreaterEqual(cal['slope'],0)
        self.assertLess(log_loss(y[1000:],predicted),log_loss(y[1000:],raw[1000:]))

    def test_single_class_calibration_and_bad_inputs(self):
        cal=fit_sigmoid([.2,.4,.6],[1,1,1]);self.assertEqual(cal['slope'],0)
        self.assertTrue(np.isfinite(cal['intercept']))
        for p,y in [([.2,np.nan],[0,1]),([.2],[0,1]),([.2,.4],[0,2])]:
            with self.assertRaises(ValueError):fit_sigmoid(p,y)

    def test_cross_fitted_calibration_and_imputation_use_only_earlier_data(self):
        f,groups=fixture(); f.loc[f.index[::9],'x']=np.nan
        train=f.iloc[:240]; test=f.iloc[241:260];audit=[]
        spec={'family':'logistic','input':'price','parameter':'C','value':.1,'id':'test'}
        bundles=fit_variants(train,test,groups['A_baseline'],spec,settings(small_config()),42,audit,{})
        self.assertAlmostEqual(bundles['raw']['estimator'].named_steps['simpleimputer'].statistics_[0],train.x.median())
        oof=[row for row in audit if row['role']=='calibration_oof_base']
        self.assertEqual(sum(row['predict_rows'] for row in oof),42)
        for row in audit:
            self.assertLess(pd.Timestamp(row['fit_target_end']),pd.Timestamp(row['predict_start']))
        self.assertEqual(bundles['sigmoid']['sigmoid']['rows'],42)
        self.assertTrue(np.isfinite(predict_bundle(bundles['sigmoid'],test)).all())

    def test_future_changes_do_not_change_earlier_predictions_or_selections(self):
        f,groups=fixture();opts=settings(small_config());frozen=[]
        with contextlib.redirect_stdout(io.StringIO()):
            a,selections,audit,_=nested_walk_forward(f,groups,opts,freeze=lambda n,s:frozen.append(s))
            changed=f.copy(); changed.loc[f.index[-42:],'target']=1-changed.target.iloc[-42:]
            changed.loc[f.index[-42:],'option']*=1000000
            b,later,_,_=nested_walk_forward(changed,groups,opts)
        columns=[c for c in a if c not in ['target','next_return','target_date','outer_fold']]
        pd.testing.assert_frame_equal(a.loc[a.outer_fold==1,columns],b.loc[b.outer_fold==1,columns])
        self.assertEqual(selections,later)  # changes are outside both folds' selection histories
        self.assertEqual(len(frozen),2)
        self.assertEqual(len(a),84)
        self.assertFalse(a[columns].isna().any().any())
        for row in audit:
            self.assertLess(pd.Timestamp(row['fit_target_end']),pd.Timestamp(row['predict_start']))

    def test_overlapping_target_periods_fail_closed(self):
        f,groups=fixture();f['target_date']=f.index+pd.offsets.BDay(5)
        with contextlib.redirect_stdout(io.StringIO()),self.assertRaisesRegex(ValueError,'overlap'):
            nested_walk_forward(f,groups,settings(small_config()))

    def test_recent_prior_control_uses_declared_tail_only(self):
        frame,_=fixture();frame['target']=0.;frame.iloc[-42:,frame.columns.get_loc('target')]=1.
        expanding=predict_bundle(prior_bundle(frame),frame.tail(1))[0]
        recent=predict_bundle(prior_bundle(frame,42),frame.tail(1))[0]
        self.assertAlmostEqual(expanding,42/len(frame))
        self.assertGreater(recent,.999)

    def test_search_budget_and_shallow_depth_bounds(self):
        for options in [{'boosting_depths':[7]},{'logistic_C':[-1]},
                        {'logistic_C':list(range(1,12))},{'refit_rows':0},
                        {'calibration_folds':50,'calibration_rows':42}]:
            with self.assertRaises(ValueError):settings({'optimization':options})

    def test_full_artifacts_and_portable_future_model_on_real_calendar_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);prices,chain,_=demo_data(root/'inputs',n=420)
            p=pd.read_csv(prices);d=pd.read_csv(chain)
            dates=mcal.get_calendar('NYSE').schedule('2018-01-01','2020-01-01').index[:len(p)]
            mapping=dict(zip(pd.to_datetime(p.date),dates));dte=pd.to_datetime(d.expiration)-pd.to_datetime(d.date)
            p.date=dates;p.to_csv(prices,index=False)
            d.date=pd.to_datetime(d.date).map(mapping);d.expiration=d.date+dte;d.to_csv(chain,index=False)
            config={**small_config(),'exchange_calendar':'NYSE','price_options_comparison':True,
                    'option_lag_sessions':1,'options_feature_columns':['atm_iv_30','put_call_skew_25d'],
                    'comparison_groups':['A_baseline','G_price_options']}
            out=root/'run'
            with contextlib.redirect_stdout(io.StringIO()): result=run(config,prices,chain,out)
            self.assertEqual(result['outer_rows'],84)
            for name in ['study_plan.json','frozen_outer_fold_01.json','frozen_outer_fold_02.json',
                         'frozen_future_specification.json','fit_audit.csv','inner_scores.csv',
                         'outer_predictions.csv','future_model.joblib']:
                self.assertTrue((out/name).exists(),name)
            self.assertGreater((out/'report.md').read_text().count('\n'),10)
            self.assertIn('prior_recent',result['groups'])
            frozen=json.loads((out/'frozen_future_specification.json').read_text())
            self.assertTrue(frozen['requires_new_data_after_freeze'])
            self.assertFalse(frozen['stale_input_forecast_emitted'])
            bundle=joblib.load(out/'future_model.joblib')
            sample=pd.read_parquet(out/'features.parquet').tail(1)
            self.assertTrue(np.isfinite(predict_bundle(bundle['probability_model'],sample)).all())
            with self.assertRaises(FileExistsError):run(config,prices,chain,out)
