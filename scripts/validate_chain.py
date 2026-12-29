"""Validate real raw exports, preserve receipts, and prepare a fixed matched study."""
import hashlib,json,re,shutil
from datetime import datetime,timezone
from pathlib import Path
import numpy as np
import pandas as pd
import yaml
from direction_model import eligible_chain
from src.data_loader import load_prices
from src.feature_engineering import build

WORK=Path(__file__).resolve().parents[1] / 'data' / 'chain_exports'
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'data/nexustrade/spy_reduced_chain_2022_2026'
RUN=ROOT/'runs/spy_options_matched_001'

def structured(path):
 x=json.loads(path.read_text())
 if x.get('isError'):raise ValueError(f'Tool error in {path.name}')
 for c in x.get('content',[]):
  if c.get('type')=='text':
   match=re.search(r'```json\s*(.*?)```',c['text'],re.S)
   if match:return json.loads(match[1])
 raise ValueError('Structured screen result missing')

if OUT.exists() or RUN.exists():raise FileExistsError('Use fresh export and run directories')
records=[];dates=[]
for filename in ['export_daily_001_status_001.json','export_daily_002_status_001.json']:
 result=structured(WORK/filename)
 if result.get('status')!='completed' or result.get('outcome')!='ROWS':raise ValueError('Export not complete')
 if result['rowCount']!=len(result['rows']):raise ValueError('Row count mismatch')
 for day in result['rows']:
  if day['export_total_contracts']!=9646 or day['export_total_sessions']!=1206:
   raise ValueError('Server changed declared export universe')
  if not isinstance(day['contracts'],list) or not 1<=len(day['contracts'])<=8:
   raise ValueError('Invalid per-session contract count')
  dates.append(day['date'])
  for contract in day['contracts']:
   if contract['date']!=day['date']:raise ValueError('Contract/session date mismatch')
   records.append(contract)
if len(set(dates))!=1206 or len(dates)!=1206 or len(records)!=9646:
 raise ValueError('Duplicate or missing export pages')
chain=pd.DataFrame(records);chain['type']=chain.type.str.strip().str.lower()
chain=chain.sort_values(['date','expiration','type','strike','ticker']).reset_index(drop=True)
if chain.duplicated(['date','expiration','strike','type']).any():raise ValueError('Duplicate option series')
initial=pd.DataFrame(structured(WORK/'export_page_001_status_001.json')['rows']).drop(columns='export_total_rows')
initial['type']=initial.type.str.strip().str.lower()
initial=initial.sort_values(['date','expiration','type','strike','ticker']).reset_index(drop=True)
pd.testing.assert_frame_equal(initial,chain.iloc[:len(initial)].reset_index(drop=True)[initial.columns],check_dtype=False)
# Verify OCC identities against the independently exported contract fields.
for row in chain.itertuples():
 match=re.fullmatch(r'O:SPY(\d{6})([CP])(\d{8})',row.ticker)
 if not match:raise ValueError('Unexpected OCC identity')
 if pd.to_datetime(match[1],format='%y%m%d')!=pd.Timestamp(row.expiration):raise ValueError('Expiry/OCC mismatch')
 if ('call' if match[2]=='C' else 'put')!=row.type:raise ValueError('Type/OCC mismatch')
 if not np.isclose(int(match[3])/1000,row.strike,rtol=0,atol=1e-9):raise ValueError('Strike/OCC mismatch')
prices_path=ROOT/'data/nexustrade/spy_options_prices_2021_2026/prices.csv'
p=load_prices(prices_path,calendar='NYSE',start='2021-01-01',end='2026-12-23')
sessions=p.loc['2022-03-07':'2026-12-23'].index
if not sessions.equals(pd.DatetimeIndex(sorted(dates),name='date')):raise ValueError('Missing/extra chain session')
np.testing.assert_allclose(pd.to_numeric(chain.underlying_close),
                          p.close.reindex(pd.to_datetime(chain.date)).to_numpy(),rtol=0,atol=1e-8)
if not np.allclose(p.close,p.unadjusted_close,rtol=0,atol=1e-8):
 raise ValueError('Underlying adjustment/as-traded basis differs; resolve before moneyness calculation')
# Check the saved shared contract filter does not silently drop any exported row.
temporary=WORK/'validated_chain.csv';chain.to_csv(temporary,index=False)
accepted=eligible_chain(temporary,p)
if len(accepted)!=len(chain):raise ValueError('Export contains contracts rejected by shared eligibility filter')
IV_COLUMNS=['atm_iv_30','put_call_skew_25d','iv_term_10_60','iv_change_5','iv_minus_realized']
cfg=yaml.safe_load((ROOT/'configs/config.yaml').read_text())
cfg.update({'exchange_calendar':'NYSE','price_start':'2021-01-01','price_end':'2026-12-23',
 'holdout_start_date':'2026-01-02','options_feature_columns':IV_COLUMNS,'option_lag_sessions':1,
 'price_options_comparison':True,'comparison_groups':['A_baseline','G_price_options','D_options']})
f,groups,_=build(prices_path,temporary,config=cfg)
labeled=f.dropna(subset=['target','next_return','target_date'])
if len(labeled)<1000:raise ValueError('Insufficient matched labeled sessions for prepared study')
# Audit coverage without exposing target values or returns before the study is frozen.
matched_test=labeled.loc['2026-01-02':]
if matched_test.empty or matched_test.target_date.min()<=pd.Timestamp('2025-12-31'):
 raise ValueError('Holdout overlaps previously inspected first-study targets')
OUT.mkdir(parents=True);RUN.mkdir(parents=True)
shutil.copy2(temporary,OUT/'chain.csv')
for file in WORK.glob('*query.json'):shutil.copy2(file,OUT/file.name)
for file in WORK.glob('*status_*.json'):shutil.copy2(file,OUT/file.name)
for file in WORK.glob('*submitted*.json'):shutil.copy2(file,OUT/file.name)
shutil.copy2(Path(__file__),OUT/'validation_source.py')
config_path=ROOT/'configs/spy_options_matched_001.yaml'
config_path.write_text(yaml.safe_dump(cfg,sort_keys=False))
provenance={'retrieved_at_utc':datetime.now(timezone.utc).isoformat(),
 'source':'NexusTrade screen_stocks querying lake.options_daily; Codex-managed OAuth',
 'period':['2022-03-07','2026-12-23'],'sessions':len(dates),'contract_rows':len(chain),
 'scope':'Reduced near-ATM and 25-delta subset at nearest 10/30/60 DTE; not a complete option chain',
 'row_selection':'Exact requests and tool receipts archived alongside CSV; source SQL is not exposed by MCP',
 'greeks':'Stored IV/delta/gamma only; no reconstruction or fill',
 'quote_timing':'Source schema audit describes final regular-session-minute NBBO at actual close',
 'greek_publication_timing':'Not independently verified; no per-Greek publication timestamp in reported columns',
 'timing_policy':'Lag options-derived features one complete underlying session; retrospective historical research, not certified point-in-time simulation',
 'adjustment_policy':'Source convention undocumented; every exported underlying_close matches price-history split-adjusted close and as-traded close on this span',
 'coverage':'All 1206 expected NYSE chain sessions present; max 8 selected rows/day; 9646/9646 pass shared contract filter',
 'cross_export_check':'All first 1000 original flat rows equal grouped export after type case normalization',
 'occ_check':'All OCC identities agree with SPY, expiry, call/put and strike',
 'optional_fields_missing':chain[['gamma','transaction_count']].isna().sum().to_dict(),
 'chain_sha256':hashlib.sha256((OUT/'chain.csv').read_bytes()).hexdigest(),
 'prices_sha256':hashlib.sha256(prices_path.read_bytes()).hexdigest(),
 'receipts':{file.name:hashlib.sha256(file.read_bytes()).hexdigest() for file in OUT.glob('*.json')},
 'cost_note':'Four billed screen submissions (availability, flat sample, two grouped pages); one oversized request rejected before submission; exact credits not returned'}
(OUT/'provenance.json').write_text(json.dumps(provenance,indent=2,default=int)+'\n')
plan={'created_before_fitting_at_utc':datetime.now(timezone.utc).isoformat(),
 'study_id':'spy_options_matched_001','scope':provenance['scope'],
 'primary_comparison':'G_price_options minus A_baseline holdout log loss on identical rows/folds/refit dates',
 'secondary_comparisons':['Fixed-family logistic price-plus-options minus logistic price','Options-only classification','Underlying intraday simulations'],
 'features':IV_COLUMNS,'options_lag_sessions':1,
 'holdout_feature_boundary':'2026-01-02','holdout_policy':'No model/threshold/search changes after holdout scoring; 2026 targets not used by spy_real_001',
 'model_search':'Existing fixed four candidates, four expanding development folds, one-row purge; refit every 21 observations',
 'uncertainty':'Paired 21-observation moving-block bootstrap, 2000 draws; secondary comparisons descriptive',
 'rows':len(labeled),'holdout_rows':len(matched_test),
 'feature_missing_fractions':f[['options_'+c for c in IV_COLUMNS]].isna().mean().to_dict(),
 'data_limitations':[provenance['greek_publication_timing'],provenance['adjustment_policy'],provenance['timing_policy']],
 'chain_sha256':provenance['chain_sha256'],'prices_sha256':provenance['prices_sha256'],
 'config_sha256':hashlib.sha256(config_path.read_bytes()).hexdigest()}
(RUN/'study_plan.json').write_text(json.dumps(plan,indent=2)+'\n')
shutil.copy2(OUT/'provenance.json',RUN/'source_provenance.json')
print(json.dumps({'status':'historical_inputs_validated','contracts':len(chain),'chain_sessions':len(dates),
 'matched_labels':len(labeled),'holdout_rows':len(matched_test),'holdout_first_feature':str(matched_test.index.min().date()),
 'holdout_first_target':str(matched_test.target_date.min().date()),'holdout_last_target':str(matched_test.target_date.max().date()),
 'feature_missing_fractions':plan['feature_missing_fractions'],'timing_limit':provenance['greek_publication_timing']},indent=2))
