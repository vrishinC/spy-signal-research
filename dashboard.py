"""Run: streamlit run dashboard.py -- --run runs/quant_demo"""
import argparse
import os
import sys
import json
from pathlib import Path
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
import streamlit as st


def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--run',default=os.getenv('OPTIONSSIGNAL_EXPERIMENT', 'runs/quant_demo')); args,_=parser.parse_known_args()
    st.set_page_config(page_title='OptionsSignal | SPY research',layout='wide')
    from src.research_dashboard import navigation
    if navigation(experiment=any(x == '--run' or x.startswith('--run=') for x in sys.argv[1:])): return
    st.title('Market Direction Research')
    root=Path(st.sidebar.text_input('Experiment directory',args.run))
    if not (root/'metrics.json').exists():
        st.info('Run python -m src.train --demo --out runs/quant_demo first.'); return
    metrics=json.loads((root/'metrics.json').read_text())
    if metrics.get('experiment_type')=='nested_optimization':
        from src.optimization_dashboard import render
        render(root,metrics); return
    st.warning('SYNTHETIC DEMONSTRATION — no market-performance evidence' if metrics['dataset']=='synthetic_demo' else 'HISTORICAL RESEARCH — input provenance requires validation')
    st.caption('Simulations and research probabilities. No live feed or order execution.')
    st.json(metrics.get('latest_forecast',{}))
    prices=pd.read_parquet(root/'prices.parquet'); features=pd.read_parquet(root/'features.parquet')
    count=st.sidebar.slider('Recent sessions',60,min(600,len(prices)),min(180,len(prices)))
    p=prices.tail(count)
    fig=go.Figure(go.Candlestick(x=p.index,open=p.open,high=p.high,low=p.low,close=p.close,name='Underlying'))
    choice=st.selectbox('Annotate confirmed pattern',['pattern_range_breakout','pattern_double_top','pattern_head_shoulders','pattern_bull_flag'])
    dates=features.index[(features[choice]==1)&features.index.isin(p.index)]
    fig.add_trace(go.Scatter(x=dates,y=prices.loc[dates,'high']*1.01,mode='markers',name=choice,marker={'symbol':'triangle-down','size':10}))
    for col,label in [('pattern_support_distance','Support'),('pattern_resistance_distance','Resistance')]:
        level=(prices.close/(features[col]+1)).reindex(p.index)
        fig.add_trace(go.Scatter(x=p.index,y=level,name=label))
    fig.update_layout(xaxis_rangeslider_visible=False)
    st.plotly_chart(fig,width='stretch')
    if (root/'latest_shap.json').exists():
        attribution=json.loads((root/'latest_shap.json').read_text())
        if 'effects' in attribution:
            st.subheader('Latest prediction: SHAP attribution')
            st.caption(attribution['output_space'])
            effects=pd.Series(attribution['effects']).head(15).rename('effect')
            st.bar_chart(effects)
        else: st.info('SHAP unavailable for this artifact; probability sensitivity is shown above.')
    st.subheader('Holdout model comparison')
    comparison=pd.DataFrame(metrics['groups']).T
    st.dataframe(comparison[['model','log_loss','roc_auc','accuracy','brier','mcc']])
    st.plotly_chart(px.bar(comparison.reset_index(),x='index',y='log_loss'),width='stretch')
    st.subheader('Probability calibration')
    fig=go.Figure(go.Scatter(x=[0,1],y=[0,1],mode='lines',name='Perfect calibration'))
    for name,entry in metrics['groups'].items():
        cal=entry['calibration']; fig.add_trace(go.Scatter(x=cal['mean_forecast'],y=cal['observed_frequency'],mode='lines+markers',name=name))
    st.plotly_chart(fig,width='stretch')
    options=[c for c in features if c.startswith('options_')]
    if options:
        selected=st.multiselect('Options and IV features',options,options[:2]); st.line_chart(features[selected])
    st.subheader('Development feature correlations')
    corr=pd.read_csv(root/'feature_correlations.csv',index_col=0)
    st.plotly_chart(px.imshow(corr,zmin=-1,zmax=1,color_continuous_scale='RdBu_r'),width='stretch')
    st.dataframe(pd.read_csv(root/'development_statistics.csv'))
    st.subheader('Underlying simulations')
    files=list(root.glob('backtest_*.csv'))
    if files:
        chosen=st.selectbox('Simulation',files,format_func=lambda p:p.stem)
        bt=pd.read_csv(chosen,index_col=0,parse_dates=True)
        pred=pd.read_csv(root/'holdout_predictions.csv',index_col=0,parse_dates=True)
        if metrics.get('evaluation_calendar'):
            buy=pd.read_csv(root/'buy_hold.csv',index_col=0,parse_dates=True)
            st.line_chart(pd.DataFrame({'simulation':bt.equity,'buy_hold_net':buy.equity}))
        else:
            st.line_chart(pd.DataFrame({'simulation':bt.equity,'buy_hold_gross':pred.buy_hold_equity_gross}))
        st.line_chart(bt[['drawdown']])
        group=st.selectbox('Prediction history',list(metrics['groups']))
        st.line_chart(pd.DataFrame({'rolling_60_accuracy':((pred[group]>=.5)==pred.target).rolling(60).mean()}))
    st.caption('Latest feature influence uses probability sensitivity to training-median replacement; it is not a causal attribution or SHAP value.')

if __name__=='__main__': main()
