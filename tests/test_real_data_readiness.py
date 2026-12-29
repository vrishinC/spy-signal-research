"""Regression cases for exchange dates, contract eligibility and sparse signals."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
import pandas_market_calendars as mcal
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from direction_model import demo_data
from src.backtest import calendar_simulation,buy_and_hold,statistics
from src.data_loader import load_prices,validate_sessions
from src.options_features import options_features


def prices(dates):
    return pd.DataFrame({'open':100.,'high':110.,'low':80.,'close':100.,'volume':1000.},
                        index=pd.DatetimeIndex(dates,name='date'))


class CalendarTests(unittest.TestCase):
    def test_holidays_and_early_close_are_valid(self):
        p=prices(['2024-07-02','2024-07-03','2024-07-05'])
        validate_sessions(p,as_of='2024-07-05T21:00:00Z')
        self.assertEqual(p.attrs['calendar_audit']['sessions'],3)

    def test_missing_session_and_extra_holiday_rejected(self):
        for dates in [['2024-07-02','2024-07-05'],
                      ['2024-07-02','2024-07-03','2024-07-04','2024-07-05']]:
            with self.subTest(dates=dates),self.assertRaisesRegex(ValueError,'Exchange calendar'):
                validate_sessions(prices(dates))

    def test_ad_hoc_closures_are_not_missing_sessions(self):
        validate_sessions(prices(['2012-10-26','2012-10-31']))  # Hurricane Sandy

    def test_explicit_bounds_detect_missing_edge_sessions(self):
        with self.assertRaisesRegex(ValueError,'2024-07-02'):
            validate_sessions(prices(['2024-07-03']),start='2024-07-02',end='2024-07-05')

    def test_early_close_completion_uses_actual_close(self):
        p=prices(['2024-07-03'])
        with self.assertRaisesRegex(ValueError,'unfinished'):
            validate_sessions(p,as_of='2024-07-03T16:59:59Z')
        validate_sessions(p,as_of='2024-07-03T17:00:00Z')

    def test_csv_and_parquet_enforce_same_calendar(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=prices(['2024-07-02','2024-07-05'])
            for suffix in ['csv','parquet']:
                path=Path(tmp)/('prices.'+suffix)
                if suffix=='csv': p.to_csv(path)
                else: p.to_parquet(path)
                with self.assertRaisesRegex(ValueError,'2024-07-03'):
                    load_prices(path,calendar='NYSE')

    def test_timestamp_is_not_silently_normalized_to_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'prices.csv'
            prices(['2024-07-03T12:00:00']).to_csv(path)
            with self.assertRaisesRegex(ValueError,'session dates'):
                load_prices(path,calendar='NYSE')


class ContractUniverseTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.path=Path(self.tmp.name)/'chain.csv'
        self.p=prices(['2024-01-02','2024-01-03'])
        self.good=pd.DataFrame([
            dict(date='2024-01-02',expiration='2024-02-01',strike=100,type=' C ',
                 bid=2,ask=2.2,volume=10,iv=.2,delta=.5,gamma=.1,transaction_count=3),
            dict(date='2024-01-02',expiration='2024-02-01',strike=100,type='P',
                 bid=2,ask=2.2,volume=20,iv=.25,delta=-.5,gamma=.2,transaction_count=4)])

    def tearDown(self): self.tmp.cleanup()

    def feature(self,rows):
        rows.to_csv(self.path,index=False)
        return options_features(self.path,self.p)

    def test_invalid_contracts_cannot_contaminate_any_feature(self):
        expected=self.feature(self.good)
        bad=[]
        cases=[('strike',-1),('strike',np.inf),('iv',np.nan),('iv',8),
               ('delta',1.1),('delta',-.2),('volume',np.inf),('volume',-1),
               ('bid',0),('ask',1),('ask',20)]
        for i,(field,value) in enumerate(cases):
            row=self.good.iloc[0].copy(); row['strike']=110+i; row['volume']=1e9
            row[field]=value; bad.append(row)
        actual=self.feature(pd.concat([self.good,pd.DataFrame(bad)],ignore_index=True))
        pd.testing.assert_frame_equal(expected,actual)
        self.assertAlmostEqual(actual.delta_weighted_activity_22_60.iloc[0],-5)
        self.assertAlmostEqual(actual.gamma_weighted_activity_22_60.iloc[0],5)
        self.assertEqual(actual.transaction_count.iloc[0],7)

    def test_invalid_optional_measures_preserve_missing_coverage(self):
        for field,value in [('gamma',np.inf),('gamma',-.1),('transaction_count',-1)]:
            rows=self.good.copy(); rows.loc[0,field]=value
            result=self.feature(rows)
            col='gamma_weighted_activity_22_60' if field=='gamma' else 'transaction_count'
            self.assertTrue(pd.isna(result[col].iloc[0]))
            self.assertTrue(np.isfinite(result.atm_iv_30.iloc[0]))

    def test_missing_chain_session_has_no_synthetic_activity(self):
        result=self.feature(self.good)
        self.assertTrue(result.iloc[1].isna().all())

    def test_duplicate_contract_fails_for_all_features(self):
        with self.assertRaisesRegex(ValueError,'Duplicate option series'):
            self.feature(pd.concat([self.good,self.good],ignore_index=True))


class ContinuousAccountingTests(unittest.TestCase):
    def setUp(self):
        self.p=prices(['2024-01-02','2024-01-03','2024-01-04'])
        self.p['close']=[100.,80.,104.]
        self.p['open']=[100.,100.,100.]
        self.targets=self.p.index[[0,2]]

    def test_missing_signal_is_cash_even_at_half_threshold(self):
        bt=calendar_simulation([.8,.8],self.targets,self.p,threshold=.5,cost_bps=0,slippage_bps=0)
        np.testing.assert_allclose(bt.net_return,[0,0,.04])
        np.testing.assert_array_equal(bt.position,[1,0,1])
        self.assertFalse(bt.signal_available.iloc[1])
        self.assertEqual(statistics(bt)['sessions'],3)
        self.assertEqual(statistics(bt)['trade_count'],2)
        self.assertAlmostEqual(bt.equity.iloc[-1],1.04)
        self.assertAlmostEqual(statistics(bt)['annualized_return'],1.04**84-1)

    def test_benchmark_preserves_omitted_session_drawdown(self):
        bt=buy_and_hold(self.p,self.targets,cost_bps=0,slippage_bps=0)
        np.testing.assert_allclose(bt.gross_return,[0,-.2,.3])
        self.assertAlmostEqual(statistics(bt)['max_drawdown'],-.2)
        self.assertAlmostEqual(bt.equity.iloc[-1],1.04)
        self.assertTrue(bt.index.equals(self.p.index.rename('execution_session')))

    def test_costs_only_on_active_intraday_sessions_and_benchmark_endpoints(self):
        bt=calendar_simulation([.8,.2],self.targets,self.p)
        np.testing.assert_allclose(bt.cost,[.0006,0,.0006])
        buy=buy_and_hold(self.p,self.targets)
        np.testing.assert_allclose(buy.cost,[.0003,0,.0003])
        one=buy_and_hold(self.p,self.p.index[:1])
        self.assertAlmostEqual(one.cost.iloc[0],.0006)

    def test_invalid_execution_dates_rejected(self):
        for dates in [[],self.targets[::-1],self.targets[[0,0]],pd.to_datetime(['2024-01-05'])]:
            with self.assertRaises(ValueError): buy_and_hold(self.p,dates)


class RealCalendarPipelineTests(unittest.TestCase):
    def test_real_run_cannot_disable_calendar(self):
        from src.train import run
        with self.assertRaisesRegex(ValueError,'require an exchange_calendar'):
            run({'exchange_calendar':None},'unused.csv',None,None,'unused','user_supplied_unverified')

    def test_real_run_defaults_to_strict_calendar_before_training(self):
        from src.train import run
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'prices.csv'
            prices(['2024-07-02','2024-07-05']).to_csv(path)
            with self.assertRaisesRegex(ValueError,'2024-07-03'):
                run({},path,None,None,Path(tmp)/'run','user_supplied_unverified')

    def test_training_exports_continuous_execution_calendar(self):
        # Fabricated values on genuine historical sessions: integration evidence only.
        from src.train import run
        from src.correlation_analysis import analyze
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); price_path,chain_path,_=demo_data(root/'inputs',n=420)
            p=pd.read_csv(price_path); chain=pd.read_csv(chain_path)
            sessions=mcal.get_calendar('NYSE').schedule('2018-01-01','2020-01-01').index[:420]
            mapping=dict(zip(pd.to_datetime(p.date),sessions))
            dte=pd.to_datetime(chain.expiration)-pd.to_datetime(chain.date)
            p.date=sessions; p.to_csv(price_path,index=False)
            chain.date=pd.to_datetime(chain.date).map(mapping)
            chain.expiration=chain.date+dte
            omitted=sessions[[390,391]]
            chain=chain.loc[~chain.date.isin(omitted)]
            chain.to_csv(chain_path,index=False)
            model=make_pipeline(SimpleImputer(strategy='median',keep_empty_features=True),
                                StandardScaler(),LogisticRegression(C=.1,max_iter=2000))
            with patch('src.train.candidates',return_value={'logistic':model}), \
                 patch('src.train.analyze',side_effect=lambda dev,cols,seed:analyze(dev,cols,seed,draws=10)):
                metrics=run({'bootstrap_draws':20},price_path,chain_path,None,root/'run','test_fixture')
            pred=pd.read_csv(root/'run/holdout_predictions.csv',parse_dates=['target_date'])
            buy=pd.read_csv(root/'run/buy_hold.csv',index_col=0,parse_dates=True)
            bt=pd.read_csv(root/'run/backtest_A_baseline_long_short.csv',index_col=0,parse_dates=True)
            self.assertTrue(buy.index.equals(bt.index))
            # A missing feature date implies no prediction for the following session.
            missing_execution=sessions[[391,392]]
            self.assertTrue((bt.loc[missing_execution,'position']==0).all())
            self.assertTrue((bt.loc[missing_execution,'cost']==0).all())
            self.assertEqual(len(bt),len(pred)+2)
            self.assertEqual(metrics['groups']['A_baseline']['long_short']['sessions'],len(bt))
            self.assertEqual(metrics['buy_hold']['sessions'],len(bt))
            manifest=json.loads((root/'run/prices.manifest.json').read_text())
            self.assertEqual(manifest['calendar_audit']['calendar'],'NYSE')
            np.testing.assert_allclose(pred.buy_hold_equity_gross,
                                       buy.gross_equity.reindex(pred.target_date).to_numpy())
