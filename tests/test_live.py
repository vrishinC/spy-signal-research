import json
import tempfile
import unittest
from pathlib import Path
import joblib
import pandas as pd
import pandas_market_calendars as mcal
from src.live import LiveService, make_forecast, market_state, next_session
from src.nexus_live import LiveDataError, MarketDataClient, parse_daily, parse_intraday
from src.live_dashboard import live_chart


def prices(start='2026-12-01', end='2026-12-23'):
    dates=mcal.get_calendar('NYSE').schedule(start,end).index
    return pd.DataFrame(dict(open=100.,high=102.,low=99.,close=101.,volume=1000.,unadjusted_close=101.), index=dates).rename_axis('date')


def intraday():
    return {'structuredContent':{'getIntradayPrices':True,'seriesInterval':'5min',
        'includeExtendedHours':True,'instruments':[{'symbol':'SPY','kind':'stock',
         'last':{'at':'2026-12-24T12:55:00-05:00','price':101.,'session':'regular'},
         'series':[{'time':'2026-12-24T12:55:00-05:00','close':101.}]}]}}


def daily():
    return {'content':[{'type':'text','text':'page 1/1\n## SPY (stock/ETF)\n'+prices('2026-12-21','2026-12-24').reset_index().to_csv(index=False)}]}


class FakeClient:
    def __init__(self):self.calls=[];self.fail=False
    def call(self,tool,args):
        self.calls.append((tool,args))
        if self.fail:raise LiveDataError('Source offline')
        return intraday() if tool=='get_intraday_prices' else daily()


class LiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.project=Path(self.tmp.name)
        self.run=self.project/'runs/test';self.run.mkdir(parents=True)
        self.spec={'frozen_at_utc':'2026-12-23T22:00:00Z','training_label_end':'2026-12-23','selected_arm':'prior'}
        self.bundle={'specification':self.spec,'probability_model':{'features':[],'estimator':None,'constant':.55,'sigmoid':None}}
        joblib.dump(self.bundle,self.run/'future_model.joblib')
        (self.run/'frozen_future_specification.json').write_text(json.dumps(self.spec))
        prices().to_parquet(self.run/'prices.parquet')
        self.client=FakeClient();self.service=LiveService(self.run,self.client,project_root=self.project)
        self.now=pd.Timestamp('2026-12-25T18:00:00Z')
    def tearDown(self):self.tmp.cleanup()

    def test_holiday_and_early_close_calendar(self):
        self.assertEqual(market_state(self.now)['state'],'closed')
        self.assertEqual(market_state(pd.Timestamp('2026-12-24T18:04:00Z'))['expected_completed'],'2026-12-23')
        self.assertEqual(market_state(pd.Timestamp('2026-12-24T18:05:00Z'))['expected_completed'],'2026-12-24')
        self.assertEqual(str(next_session('2026-12-24',self.now)[0].date()),'2026-12-28')

    def test_poll_journal_and_rate_limit(self):
        first=self.service.poll(self.now,True)
        self.assertEqual(first['forecast']['target_date'],'2026-12-28')
        self.assertEqual(first['forecast']['probability_up'],.55)
        self.assertTrue(first['forecast']['prospective_eligible'])
        self.service.poll(self.now+pd.Timedelta(minutes=1))
        self.assertEqual(len(self.client.calls),2)
        second=self.service.poll(self.now+pd.Timedelta(minutes=2),True)
        self.assertEqual(second['forecast']['issued_at_utc'],first['forecast']['issued_at_utc'])
        self.assertEqual(len((self.service.cache/'predictions.jsonl').read_text().splitlines()),1)

    def test_partial_daily_input_is_not_used(self):
        result=self.service.poll(pd.Timestamp('2026-12-24T17:59:00Z'),True)
        self.assertIsNone(result['forecast'])
        self.assertEqual(self.service.prices.index[-1],pd.Timestamp('2026-12-23'))

    def test_cache_outage_retains_price_and_labels_error(self):
        first=self.service.poll(self.now,True);self.client.fail=True
        result=self.service.poll(self.now+pd.Timedelta(minutes=2),True)
        self.assertEqual(result['intraday'],first['intraday'])
        self.assertIn('Source offline',result['errors'])
        self.assertNotEqual(result['intraday']['fetched_at'],result['checked_at'])

    def test_future_cached_daily_input_fails_closed(self):
        self.service.prices=prices(end='2026-12-28')
        result=self.service.poll(self.now,True)
        self.assertIsNone(result['forecast'])
        self.assertTrue(any('unfinished' in e for e in result['errors']))

    def test_issue_after_open_not_prospective(self):
        result=make_forecast(prices(end='2026-12-24'),self.bundle,'abc',pd.Timestamp('2026-12-28T16:00:00Z'),self.project/'journal')
        self.assertFalse(result['prospective_eligible'])
        self.assertEqual(result['target_status'],'in_progress')

    def test_pre_freeze_input_is_research_only(self):
        self.bundle['specification']['frozen_at_utc']='2026-12-25T00:55:02Z'
        result=make_forecast(prices(end='2026-12-24'),self.bundle,'abc',self.now,self.project/'journal')
        self.assertFalse(result['prospective_eligible'])
        self.assertIn('Input session closed before the model freeze',result['eligibility_notes'])

    def test_expired_and_unavailable_features_rejected(self):
        with self.assertRaisesRegex(LiveDataError,'ended'):
            make_forecast(prices(end='2026-12-24'),self.bundle,'abc',pd.Timestamp('2026-12-28T22:00:00Z'),self.project/'journal')
        self.bundle['probability_model']['features']=['options_skew']
        with self.assertRaisesRegex(LiveDataError,'additional live features'):
            make_forecast(prices(end='2026-12-24'),self.bundle,'abc',self.now,self.project/'journal')

    def test_live_price_chart_and_forecast_target(self):
        state=self.service.poll(self.now,True)
        self.assertEqual(live_chart(state,'Intraday prices').data[0].type,'scatter')
        candles=live_chart(state,'Daily candles + latest forecast')
        self.assertEqual(candles.data[0].type,'candlestick')
        self.assertEqual(candles.data[1].x[0],'2026-12-28')

    def test_bad_intraday_future_time_and_pagination_rejected(self):
        data=intraday();data['structuredContent']['instruments'][0]['last']['at']='2026-12-28T12:55:00-05:00'
        with self.assertRaises(LiveDataError):parse_intraday(data,self.now)
        data=intraday();data['structuredContent']['instruments'][0]['symbol']='QQQ'
        with self.assertRaises(LiveDataError):parse_intraday(data,self.now)
        data=daily();data['content'][0]['text']=data['content'][0]['text'].replace('page 1/1','page 1/2')
        with self.assertRaises(LiveDataError):parse_daily(data)

    def test_client_is_spy_read_only_and_trusted_run_only(self):
        client=MarketDataClient(self.project)
        with self.assertRaises(LiveDataError):client.call('create_order',{'symbols':['SPY']})
        with self.assertRaises(LiveDataError):client.call('get_price_history',{'symbols':['QQQ']})
        with self.assertRaises(LiveDataError):LiveService(self.project,self.client,project_root=self.project)


class LiveDashboardTests(unittest.TestCase):
    def test_paused_feed_makes_no_requests_and_manual_refresh_works(self):
        from unittest.mock import Mock, patch
        from streamlit.testing.v1 import AppTest
        service=Mock()
        service.state={}
        service.poll.return_value={'checked_at':'2026-12-25T18:00:00Z', 'market_state':'closed', 'errors':[], 'daily_bars':[]}
        with patch('src.live_dashboard.get_service',return_value=service):
            app=AppTest.from_string("from src.live_dashboard import render_live\nrender_live('runs/test')").run()
            self.assertFalse(app.exception)
            self.assertEqual(service.poll.call_count,1)
            app.checkbox[0].uncheck().run()
            self.assertFalse(app.exception)
            self.assertEqual(service.poll.call_count,1)
            app.button[0].click().run()
            self.assertFalse(app.exception)
            service.poll.assert_called_with(force=True)
