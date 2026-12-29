"""python -m src.train --demo --out runs/quant_demo"""
import argparse
import hashlib
import json
from pathlib import Path
import inspect
import joblib
import numpy as np
import pandas as pd
import yaml
from sklearn.pipeline import make_pipeline
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import TimeSeriesSplit
from sklearn.base import clone
from sklearn.dummy import DummyClassifier
from direction_model import demo_data,fit_one,probability,holdout_predict,paired_log_loss_interval
from .feature_engineering import build
from .evaluate import evaluate
from .backtest import simulate,statistics,calendar_simulation,buy_and_hold
from .correlation_analysis import analyze
from .data_loader import snapshot
from .predict import forecast
from .explain import explain


def candidates(seed):
    args={'alpha':10.} if 'alpha' in inspect.signature(LogisticRegression).parameters else {'C':.1}
    result={'logistic':make_pipeline(SimpleImputer(strategy='median',keep_empty_features=True),StandardScaler(),LogisticRegression(**args,max_iter=2000,random_state=seed)),
            'random_forest':make_pipeline(SimpleImputer(strategy='median',keep_empty_features=True),RandomForestClassifier(n_estimators=120,max_depth=5,min_samples_leaf=15,n_jobs=1,random_state=seed))}
    from xgboost import XGBClassifier
    from lightgbm import LGBMClassifier
    result['xgboost']=make_pipeline(SimpleImputer(strategy='median',keep_empty_features=True),XGBClassifier(n_estimators=80,max_depth=2,learning_rate=.03,reg_lambda=5,subsample=1,colsample_bytree=1,n_jobs=1,random_state=seed,eval_metric='logloss'))
    result['lightgbm']=make_pipeline(SimpleImputer(strategy='median',keep_empty_features=True),LGBMClassifier(n_estimators=80,num_leaves=7,max_depth=3,min_child_samples=30,learning_rate=.03,reg_lambda=5,n_jobs=1,random_state=seed,verbosity=-1))
    return result


def select(dev,cols,seed):
    choices=candidates(seed); results={}; oof={}
    for name,model in choices.items():
        losses=[]; parts=[]
        for tr,va in TimeSeriesSplit(n_splits=4,gap=1).split(dev):
            train,val=dev.iloc[tr],dev.iloc[va]
            if train.target.nunique()<2: raise ValueError('Single-class development fold')
            if train.target_date.iloc[-1]>=val.index[0]: raise ValueError('Overlapping target periods')
            fitted=fit_one(model,train,cols); prob=probability(fitted,val[cols])
            losses.append(evaluate(val.target,prob)['log_loss'])
            parts.append(pd.DataFrame({'prob':prob,'return':val.next_return},index=val.index))
        results[name]=float(np.mean(losses)); oof[name]=pd.concat(parts)
    winner=min(results,key=results.get)
    return winner,choices[winner],results,oof[winner]


def run(config,prices,chain,vix,out,dataset):
    config=dict(config)
    if dataset=='synthetic_demo':
        config['exchange_calendar']=None
    else:
        config.setdefault('exchange_calendar','NYSE')
        if not config['exchange_calendar']:
            raise ValueError('Real-data runs require an exchange_calendar')
    out=Path(out)
    if (out/'metrics.json').exists(): raise ValueError('Choose a fresh output directory; preserve prior experiments')
    out.mkdir(parents=True,exist_ok=True)
    if config.get('target')=='close_to_close':
        # Classification supported; open-to-close execution assumptions cannot be reused.
        execution=False
    else: execution=True
    all_f,groups,p=build(prices,chain,vix,config)
    f=all_f.dropna(subset=['target','next_return','target_date'])
    if len(f)<300: raise ValueError('Need at least 300 eligible labeled sessions; 1000+ preferred')
    fraction=config.get('holdout_fraction',.2)
    if not 0<fraction<.5: raise ValueError('Holdout fraction must be between 0 and .5')
    if config.get('holdout_start_date'):
        boundary=pd.Timestamp(config['holdout_start_date'])
        if boundary.tzinfo is not None or pd.isna(boundary) or boundary!=boundary.normalize():
            raise ValueError('holdout_start_date must be a timezone-naive session date')
        start=int(f.index.searchsorted(boundary))
        if start<10 or start>=len(f):
            raise ValueError('holdout_start_date must leave development and holdout observations')
    else:
        start=int(len(f)*(1-fraction))
    dev=f.iloc[:start-1]; test=f.iloc[start:]
    seed=config.get('seed',42); block=config.get('refit_sessions',21)
    if block<1: raise ValueError('Positive refit interval required')
    if dev.target.nunique()<2 or test.target.nunique()<2: raise ValueError('Both classes needed')
    snapshot(p,prices,out/'prices.parquet','OHLCV',config.get('symbol','SPY'))
    all_f.to_parquet(out/'features.parquet')
    experiment={'dataset':dataset,'config':config,'feature_groups':groups,
                'development_end':str(dev.index[-1]),'holdout_start':str(test.index[0]),
                'input_sha256':{name:hashlib.sha256(Path(path).read_bytes()).hexdigest() for name,path in [('prices',prices),('chain',chain),('vix',vix),*config.get('context',{}).items()] if path}}
    (out/'experiment.json').write_text(json.dumps(experiment,indent=2)+'\n')
    selections={}
    for group,cols in groups.items():
        name,model,cv,oof=select(dev,cols,seed)
        # Threshold chosen only on development out-of-fold observations, with fixed costs.
        costs={key:config.get(key,default) for key,default in [('cost_bps',2),('slippage_bps',1),('commission_bps',0)]}
        costs['cost_bps']=config.get('one_way_cost_bps',2)
        thresholds=config.get('threshold_candidates',[.5,.55,.6])
        threshold=max(thresholds,key=lambda t:simulate(oof.prob,oof['return'],t,**costs).net_return.mean()) if execution else .55
        selections[group]=(name,model,cols,cv,threshold)
    # Freeze group, algorithms and thresholds BEFORE any holdout scoring.
    chosen=min(selections,key=lambda g:min(selections[g][3].values()))
    frozen={g:{'model':v[0],'cv_log_loss':v[3],'threshold':v[4]} for g,v in selections.items()}
    (out/'frozen_specification.json').write_text(json.dumps({'selected_group':chosen,'groups':frozen},indent=2)+'\n')
    preds=test[['target','target_date','next_return']].copy(); metrics={'dataset':dataset,'rows':len(f),'holdout_rows':len(test),'selected_group':chosen,'groups':{}}
    preds['prior']=holdout_predict(f,start,DummyClassifier(strategy='prior'),groups['A_baseline'],block)
    # Previous session direction is known at t, while target is session t+1.
    preds['previous_day']=((p.close/p.open-1)>0).reindex(test.index).astype(float)
    preds['momentum']=((p.close/p.close.shift(5)-1)>0).reindex(test.index).astype(float)
    logistic=candidates(seed)['logistic']
    preds['logistic_baseline']=holdout_predict(f,start,logistic,groups['A_baseline'],block)
    baseline_names=['prior','previous_day','momentum','logistic_baseline']
    if 'G_price_options' in groups:
        # Prespecified same-family sensitivity, on the exact same dates and refits.
        preds['logistic_price_options']=holdout_predict(f,start,logistic,groups['G_price_options'],block)
        baseline_names.append('logistic_price_options')
    metrics['baselines']={n:evaluate(test.target,preds[n]) for n in baseline_names}
    backtests={}
    for group,(name,model,cols,cv,threshold) in selections.items():
        prob=holdout_predict(f,start,model,cols,block); preds[group]=prob
        entry={'model':name,'cv_log_loss':cv,'threshold':threshold,**evaluate(test.target,prob)}
        if execution:
            for style,long_short in [('long_cash',False),('long_short',True)]:
                bt=calendar_simulation(prob,test.target_date,p,threshold=threshold,long_short=long_short,**costs)
                bt.to_csv(out/f'backtest_{group}_{style}.csv'); backtests[group+'_'+style]=bt
                entry[style]=statistics(bt)
        metrics['groups'][group]=entry
    if 'E_combined' in preds:
        metrics['combined_vs_baseline_uncertainty']=paired_log_loss_interval(test.target,preds.A_baseline,preds.E_combined,draws=config.get('bootstrap_draws',2000))
    if 'G_price_options' in preds:
        metrics['price_options_vs_baseline_uncertainty']=paired_log_loss_interval(
            test.target,preds.A_baseline,preds.G_price_options,draws=config.get('bootstrap_draws',2000))
        metrics['logistic_price_options_vs_price_uncertainty']=paired_log_loss_interval(
            test.target,preds.logistic_baseline,preds.logistic_price_options,draws=config.get('bootstrap_draws',2000))
    # Buy-and-hold includes overnight exposure and so has a different risk profile.
    buy=buy_and_hold(p,test.target_date,**costs)
    preds['buy_hold_equity_gross']=buy.gross_equity.reindex(pd.DatetimeIndex(test.target_date)).to_numpy()
    metrics['evaluation_calendar']={'start':str(buy.index[0].date()),'end':str(buy.index[-1].date()),
        'sessions':len(buy),'signal_sessions':len(test),'missing_signal_policy':'cash',
        'backtest_index':'execution_session'}
    metrics['buy_hold']={**statistics(buy),'trade_count':1,'round_trip_turnover':2.,
                         'gross_total_return':float(buy.gross_equity.iloc[-1]-1),
                         'note':'Continuous session exposure including overnight; excludes cash distributions. One entry and one exit charged.'}
    buy.to_csv(out/'buy_hold.csv')
    for regime in [c for c in f if c.startswith('regime_')]:
        mask=test[regime]==1
        if mask.sum()>10: metrics.setdefault('regime_scores',{})[regime]={'rows':int(mask.sum()),**evaluate(test.target[mask],preds.loc[mask,chosen])}
    analysis_cols=list(dict.fromkeys(sum(groups.values(),[])))
    correlations,matrix=analyze(dev,analysis_cols,seed)
    correlations.to_csv(out/'development_statistics.csv',index=False); matrix.to_csv(out/'feature_correlations.csv')
    name,model,cols,cv,threshold=selections[chosen]
    fitted=fit_one(model,f,cols)
    bundle={'model':fitted,'features':cols,'threshold':threshold,'config':config,
            'training_medians':f[cols].median().fillna(0).to_dict(),'dataset':dataset}
    joblib.dump(bundle,out/'model.joblib')
    metrics['latest_forecast']=forecast(bundle,all_f)
    try:
        attribution=explain(bundle,f,all_f.iloc[[-1]])
    except (ValueError,TypeError,NotImplementedError) as exc:
        attribution={'status':'unavailable','exception_type':type(exc).__name__}
    (out/'latest_shap.json').write_text(json.dumps(attribution,indent=2,allow_nan=False)+'\n')
    preds.to_csv(out/'holdout_predictions.csv',index_label='feature_date')
    (out/'metrics.json').write_text(json.dumps(metrics,indent=2,allow_nan=False)+'\n')
    print(json.dumps({'dataset':dataset,'holdout_rows':len(test),'selected_group':chosen,'output':str(out)},indent=2))
    return metrics


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',default='configs/config.yaml'); parser.add_argument('--demo',action='store_true')
    parser.add_argument('--prices'); parser.add_argument('--chain'); parser.add_argument('--vix'); parser.add_argument('--out',required=True)
    args=parser.parse_args(); config=yaml.safe_load(Path(args.config).read_text())
    if args.demo:
        prices,chain,vix=demo_data(Path(args.out)/'synthetic_data',n=1250)
        dataset='synthetic_demo'
    else:
        if not args.prices: parser.error('--prices required without --demo')
        prices,chain,vix=args.prices,args.chain,args.vix; dataset='user_supplied_unverified'
    run(config,prices,chain,vix,args.out,dataset)

if __name__=='__main__': main()
