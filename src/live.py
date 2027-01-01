"""Latest SPY prices and frozen next-session forecasts, separate from backtests."""
import fcntl
import hashlib
import io
import json
import os
import tempfile
import threading
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pandas_market_calendars as mcal

from direction_model import read_prices
from .inference import inference_frame
from .data_loader import validate_sessions
from .nexus_live import LiveDataError, parse_daily, parse_intraday
from .optimize import predict_bundle

TZ = 'America/New_York'


def utc_time(value=None):
    now = pd.Timestamp.now(tz='UTC') if value is None else pd.Timestamp(value)
    if now.tzinfo is None: raise LiveDataError('An explicit timezone is required for live timestamps.')
    return now.tz_convert('UTC')


def schedule_around(now):
    day = now.tz_convert(TZ).date()
    return mcal.get_calendar('NYSE').schedule(start_date=pd.Timestamp(day)-pd.Timedelta(days=20),
                                             end_date=pd.Timestamp(day)+pd.Timedelta(days=20))


def market_state(now, settle_minutes=5):
    schedule = schedule_around(now)
    complete = schedule.loc[schedule.market_close+pd.Timedelta(minutes=settle_minutes)<=now]
    if complete.empty: raise LiveDataError('No completed exchange session found.')
    today = pd.Timestamp(now.tz_convert(TZ).date())
    if today not in schedule.index: state = 'closed'
    elif now<schedule.loc[today,'market_open']: state = 'pre_market'
    elif now<schedule.loc[today,'market_close']: state = 'open'
    else: state = 'post_market'
    return dict(state=state,expected_completed=complete.index[-1].strftime('%Y-%m-%d'),
                schedule=schedule)


def atomic_json(path, value):
    path = Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    handle = tempfile.NamedTemporaryFile('w',dir=path.parent,delete=False,encoding='utf-8')
    try:
        with handle:
            json.dump(value,handle,indent=2,allow_nan=False,default=str);handle.write('\n')
            handle.flush();os.fsync(handle.fileno())
        os.replace(handle.name,path)
    finally:
        if Path(handle.name).exists():Path(handle.name).unlink()


def log_prediction(path, record):
    """Keep first issuance immutable and deduplicate across dashboard sessions/processes."""
    identity = {k:record[k] for k in ['model_sha256','feature_date','target_date','input_sha256','probability_up']}
    record = {**record,'prediction_id':hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()}
    path = Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('a+',encoding='utf-8') as stream:
        fcntl.flock(stream.fileno(),fcntl.LOCK_EX)
        try:
            stream.seek(0)
            for line in stream:
                try: existing = json.loads(line)
                except json.JSONDecodeError:raise LiveDataError('Forecast journal is invalid; preserve it for review before refreshing.')
                if existing.get('prediction_id')==record['prediction_id']:return existing
            stream.seek(0,os.SEEK_END);stream.write(json.dumps(record,allow_nan=False)+'\n')
            stream.flush();os.fsync(stream.fileno())
            return record
        finally:fcntl.flock(stream.fileno(),fcntl.LOCK_UN)


def next_session(feature_date, now):
    schedule = schedule_around(now)
    following = schedule.loc[schedule.index>pd.Timestamp(feature_date)]
    if following.empty:raise LiveDataError('Unable to determine the next exchange session.')
    date = following.index[0]
    return date, following.iloc[0].market_open, following.iloc[0].market_close


def make_forecast(prices, bundle, model_sha, now, log_path, *, chain=None):
    now = utc_time(now)
    spec = bundle['specification']; model = bundle['probability_model']
    feature_date = prices.index[-1]; frozen = utc_time(spec['frozen_at_utc'])
    if now<frozen:raise LiveDataError('System clock precedes the saved model freeze.')
    if feature_date<=pd.Timestamp(spec['training_label_end']):
        raise LiveDataError('Waiting for a completed daily input after the model training labels.')
    columns = model['features']
    features = inference_frame(prices, bundle, now, chain).tail(1)
    probability = float(predict_bundle(model,features)[0])
    if not np.isfinite(probability) or not 0 <= probability <= 1:
        raise LiveDataError('The saved model returned an invalid probability.')
    target, opened, closed = next_session(feature_date,now)
    if now>=closed:raise LiveDataError('The forecast target session has ended; waiting for a newer completed daily bar.')
    feature_schedule=mcal.get_calendar('NYSE').schedule(feature_date,feature_date)
    if feature_schedule.empty:raise LiveDataError('Forecast input is not an exchange session.')
    input_close=feature_schedule.iloc[0].market_close
    row={c:float(prices.iloc[-1][c]) for c in ['open','high','low','close','volume']}
    if input_close > now:
        raise LiveDataError('Cannot forecast from an unfinished session.')
    if columns:
        row.update(features.iloc[0].to_dict())
    fingerprint=hashlib.sha256(json.dumps(row,sort_keys=True).encode()).hexdigest()
    preopen = now<opened
    after_freeze = input_close>frozen
    reasons=[]
    if not preopen:reasons.append('First issued after the target session opened')
    if not after_freeze:reasons.append('Input session closed before the model freeze')
    record=dict(model_sha256=model_sha,model=spec['selected_arm'],feature_date=str(feature_date.date()),
                input_session_close_utc=input_close.isoformat(),target_date=str(target.date()),
                target_open_utc=opened.isoformat(),target_close_utc=closed.isoformat(),
                issued_at_utc=now.isoformat(),probability_up=probability,
                probability_down_or_flat=1-probability,input_sha256=fingerprint,
                prospective_eligible=preopen and after_freeze,eligibility_notes=reasons,
                horizon='Target session open-to-close direction',
                model_is_constant_prior=model.get('estimator') is None)
    if log_path is not None: record=log_prediction(log_path,record)
    return {**record,'target_status':'upcoming' if now<opened else 'in_progress'}


class FrozenModel:
    def __init__(self,run_path,project_root=None,*,require_prior=False):
        self.project = Path(project_root or Path(__file__).resolve().parents[1]).resolve()
        self.run = Path(run_path).resolve()
        if not self.run.is_relative_to(self.project/'runs'):
            raise LiveDataError('Live mode supports trusted local runs inside this project runs directory.')
        model_path=self.run/'future_model.joblib'
        prior_slot = self.run == self.project/'runs/spy_optimization_001'
        use_prior = prior_slot and not model_path.exists()
        if require_prior and not use_prior:
            raise LiveDataError('Unexpected benchmark selection. Review the frozen artifacts.')
        if use_prior:
            # Portable data-only prior. No training rows or serialized Python objects.
            model_path = self.project/'models/spy_daily_prior.json'
            if not model_path.is_file():
                raise LiveDataError('Missing frozen daily prior.')
            self.bundle = json.loads(model_path.read_text())
            model = self.bundle['probability_model']
            if (self.bundle['specification']['selected_arm'] != 'prior'
                    or model['estimator'] is not None or model['features']
                    or model['sigmoid'] is not None or not 0 <= model['constant'] <= 1):
                raise LiveDataError('Invalid frozen daily prior.')
        else:
            if not model_path.is_file():
                raise LiveDataError('This run has no frozen future-model bundle.')
            self.bundle=joblib.load(model_path)  # trusted locally authored optimization artifact only
            specification=json.loads((self.run/'frozen_future_specification.json').read_text())
            if specification!=self.bundle['specification']:
                raise LiveDataError('Saved model and specification disagree; live prediction is paused.')
        self.artifact_path = model_path
        self.model_sha=hashlib.sha256(model_path.read_bytes()).hexdigest()


class LiveService(FrozenModel):
    def __init__(self,run_path,client,project_root=None,refresh_seconds=60):
        super().__init__(run_path, project_root)
        self.cache = self.project/'data/live_spy'/self.model_sha[:16]
        self.cache.mkdir(parents=True,exist_ok=True)
        self.client=client;self.refresh_seconds=refresh_seconds
        self.lock=threading.RLock();self.last_attempt=0.;self.state={}
        cache_path=self.cache/'latest.json'
        if cache_path.exists():
            try:self.state=json.loads(cache_path.read_text())
            except (ValueError,OSError):self.state={}
        seed=pd.read_parquet(self.run/'prices.parquet')
        if seed.index.name!='date':seed.index.name='date'
        self.prices=seed
        daily_path=self.cache/'daily_prices.csv'
        if daily_path.exists():
            try:self.prices=read_prices(daily_path)
            except (ValueError,OSError):pass
        self.prices['unadjusted_close']=pd.to_numeric(self.prices.get('unadjusted_close',self.prices.close),errors='raise')

    def _daily(self,now,expected,force):
        if self.prices.index[-1]>=pd.Timestamp(expected) and not force:return
        start=(self.prices.index[-1]-pd.Timedelta(days=7)).strftime('%Y-%m-%d')
        raw=self.client.call('get_price_history',dict(symbols=['SPY'],start_date=start,
                             end_date=str(now.tz_convert(TZ).date()),page=1,page_size=5000))
        fresh=parse_daily(raw)
        fresh=read_prices(io.StringIO(fresh.to_csv(index=False)))
        fresh['unadjusted_close']=pd.to_numeric(fresh.unadjusted_close,errors='raise')
        calendar=mcal.get_calendar('NYSE').schedule(fresh.index.min(),fresh.index.max())
        if not fresh.index.isin(calendar.index).all() or (fresh.index>pd.Timestamp(now.tz_convert(TZ).date())).any():
            raise LiveDataError('Invalid future/non-session daily rows were rejected.')
        if not np.isfinite(fresh.unadjusted_close).all() or not np.allclose(fresh.close,fresh.unadjusted_close,rtol=0,atol=1e-8):
            raise LiveDataError('A price-adjustment basis change requires a historical-data refresh before prediction.')
        # No partial-session or not-yet-settled bars can enter the model inputs.
        complete_dates=calendar.index[calendar.market_close+pd.Timedelta(minutes=5)<=now]
        fresh=fresh.loc[fresh.index.isin(complete_dates)]
        combined=pd.concat([self.prices,fresh]);combined=combined.loc[~combined.index.duplicated(keep='last')].sort_index()
        validate_sessions(combined,'NYSE',as_of=now)
        self.prices=combined
        temporary=self.cache/f'daily_prices.{os.getpid()}.tmp'
        combined.to_csv(temporary,index_label='date');os.replace(temporary,self.cache/'daily_prices.csv')
        self.state['daily_fetched_at']=now.isoformat()
        atomic_json(self.cache/'latest_daily_receipt.json',raw)

    def poll(self,now=None,force=False):
        now=utc_time(now)
        with self.lock:
            if not force and time.monotonic()-self.last_attempt<self.refresh_seconds:return dict(self.state)
            self.last_attempt=time.monotonic();clock=market_state(now)
            self.state.update(checked_at=now.isoformat(),market_state=clock['state'],
                              expected_completed_session=clock['expected_completed'],errors=[],forecast=None)
            today = pd.Timestamp(now.tz_convert(TZ).date())
            session = clock['schedule']
            self.state['regular_session'] = (
                [session.loc[today, key].isoformat() for key in ('market_open', 'market_close')]
                if today in session.index else None
            )
            # Request a short window, respecting the source's compact-series budget.
            day=pd.Timestamp(now.tz_convert(TZ).date());past=clock['schedule'].loc[clock['schedule'].index<=day]
            start=(pd.Timestamp(past.index[-1].date(),tz=TZ)+pd.Timedelta(hours=4)).tz_convert('UTC')
            if start>=now:start=now-pd.Timedelta(days=1)
            start=max(start,now-pd.Timedelta(days=7))
            try:
                raw=self.client.call('get_intraday_prices',dict(symbols=['SPY'],start=start.isoformat(),
                                     end=now.isoformat(),interval='5min',include_extended_hours=True))
                self.state['intraday']=parse_intraday(raw,now)
                atomic_json(self.cache/'latest_intraday_receipt.json',raw)
            except (LiveDataError,ValueError,OSError) as error:
                self.state['errors'].append(str(error))
            try:
                if self.prices.index[-1] > pd.Timestamp(clock['expected_completed']):
                    raise LiveDataError('Cached daily inputs include a future or unfinished session; live prediction is paused.')
                self._daily(now,clock['expected_completed'],force)
                self.state['daily_last_session']=str(self.prices.index[-1].date())
                if self.prices.index[-1]<pd.Timestamp(clock['expected_completed']):
                    raise LiveDataError(f"Waiting for the completed daily SPY bar for {clock['expected_completed']}.")
                self.state['forecast']=make_forecast(self.prices,self.bundle,self.model_sha,now,
                                                    self.cache/'predictions.jsonl')
            except (LiveDataError,ValueError,OSError) as error:
                self.state['errors'].append(str(error))
            self.state['daily_bars']=[dict(date=str(date.date()),**{c:float(row[c]) for c in ['open','high','low','close','volume']})
                                      for date,row in self.prices.loc[:clock['expected_completed']].tail(90).iterrows()]
            atomic_json(self.cache/'latest.json',self.state)
            return dict(self.state)
