"""Read-only viewer for saved nested optimization experiments."""
import json
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st


def forecast_chart(prices, probabilities, arm, sessions, cutoff):
    """Place forecasts on target sessions, preserving their earlier feature dates."""
    forecast = probabilities[['target_date', arm, 'next_return']].copy()
    forecast['feature_date'] = forecast.index.strftime('%Y-%m-%d')
    forecast['target_date'] = pd.to_datetime(forecast.target_date)
    if forecast.target_date.duplicated().any():
        raise ValueError('Duplicate forecast target sessions')
    if not (pd.DatetimeIndex(forecast.target_date) > forecast.index).all():
        raise ValueError('Forecast targets must follow their feature dates')
    forecast = forecast.rename(columns={arm:'probability_up'}).set_index('target_date')
    window = prices.loc[forecast.index.min():forecast.index.max()].tail(sessions)
    aligned = forecast.reindex(window.index)
    figure = make_subplots(rows=2, cols=1, shared_xaxes=True,
                           vertical_spacing=.04, row_heights=[.73,.27])
    figure.add_trace(go.Candlestick(x=window.index, open=window.open, high=window.high,
                                   low=window.low, close=window.close, name='SPY'),row=1,col=1)
    for upward, color, symbol, label in [(True,'#16a34a','triangle-up','Forecast up'),
                                        (False,'#dc2626','triangle-down','Forecast down')]:
        mask = ((aligned.probability_up >= cutoff) & (aligned.probability_up > .5)
                if upward else (aligned.probability_up <= 1-cutoff) & (aligned.probability_up < .5))
        selected = aligned.loc[mask]
        custom = pd.DataFrame({'feature_date':selected.feature_date,
                               'target_date':selected.index.strftime('%Y-%m-%d'),
                               'probability_up':selected.probability_up,
                               'realized_return':selected.next_return}).to_numpy()
        figure.add_trace(go.Scatter(x=selected.index,
             y=window.loc[mask,'low']*.996 if upward else window.loc[mask,'high']*1.004,
             mode='markers', name=label, marker=dict(color=color,symbol=symbol,size=10),
             customdata=custom,
             hovertemplate='Forecast based on: %{customdata[0]}<br>Predicted session: %{customdata[1]}<br>Up probability: %{customdata[2]:.1%}<br>Realized open-to-close return: %{customdata[3]:+.2%}<extra></extra>'),row=1,col=1)
    figure.add_trace(go.Scatter(x=window.index,y=aligned.probability_up,mode='lines',
                               name='Up probability for charted session',connectgaps=False,
                               line=dict(color='#2563eb'),hovertemplate='%{x|%Y-%m-%d}<br>Up probability: %{y:.1%}<extra></extra>'),row=2,col=1)
    figure.add_hline(y=.5,line_dash='dot',line_color='#64748b',row=2,col=1)
    if cutoff > .5:
        figure.add_hline(y=cutoff,line_dash='dash',line_color='#16a34a',row=2,col=1)
        figure.add_hline(y=1-cutoff,line_dash='dash',line_color='#dc2626',row=2,col=1)
    figure.update_yaxes(title_text='SPY price ($)',row=1,col=1)
    figure.update_yaxes(title_text='P(up)',range=[0,1],tickformat='.0%',row=2,col=1)
    figure.update_xaxes(rangeslider_visible=False)
    figure.update_layout(height=720,hovermode='closest',legend=dict(orientation='h'),
                         margin=dict(l=15,r=15,t=25,b=15))
    return figure, aligned


def render_spy_chart(root, probabilities, arms):
    st.subheader('SPY chart with model forecasts')
    model = st.selectbox('Model on SPY chart',arms,index=arms.index('nested_selector'))
    prices = pd.read_parquet(root/'prices.parquet')
    targets = pd.to_datetime(probabilities.target_date)
    available = len(prices.loc[targets.min():targets.max()])
    sessions = st.slider('SPY chart sessions',20,available,min(180,available))
    cutoff = st.slider('Forecast confidence cutoff',.50,.70,.50,.01,
                       help='Up arrows require P(up) at least this value; down arrows require P(down) at least this value.')
    figure, aligned = forecast_chart(prices,probabilities,model,sessions,cutoff)
    st.plotly_chart(figure,width='stretch')
    st.caption('Green ▲ = forecast up; red ▼ = forecast down. Markers sit on the predicted session, using the preceding feature date shown on hover. They show historical direction forecasts, not executed trades. The cutoff changes the display only.')
    st.caption(f"Showing {sessions} completed sessions through {aligned.index.max().date()}. These are saved historical forecasts. The live feed and frozen daily candidate appear above.")


def render(root, metrics):
    import os
    if os.environ.get("OPTIONSSIGNAL_MANAGED"):
        st.caption("See Forecast Monitor for the scheduled forecasts and Market Monitor for saved prices.")
    else:
        from .live_dashboard import render_live
        render_live(root)
    st.divider()
    st.warning('RETROSPECTIVE OPTIMIZATION — historical outcomes were previously inspected')
    st.caption('Nested chronological validation; no untouched final test or live trading signal. Historical Greek publication timing remains unverified.')
    probabilities = pd.read_csv(root/'outer_predictions.csv',index_col=0,parse_dates=True)
    arms = list(metrics['groups'])
    render_spy_chart(root,probabilities,arms)
    st.subheader('Nested walk-forward comparison')
    st.write(f"{metrics['outer_rows']} forward predictions across {metrics['outer_folds']} outer windows. Model weights and calibrators update using earlier labels only.")
    table = pd.DataFrame(metrics['groups']).T
    st.dataframe(table[['model','log_loss','brier','roc_auc','accuracy','ece_5_bins']])
    primary = metrics['primary']
    st.metric('Inner-selected policy minus historical prior: log loss', f"{primary['mean']:+.6f}")
    st.caption(f"Descriptive paired 95% block interval [{primary['ci95'][0]:+.6f}, {primary['ci95'][1]:+.6f}]. Negative favors the selected policy. Secondary comparisons have no multiplicity correction.")
    folds = pd.read_csv(root/'outer_fold_metrics.csv')
    st.plotly_chart(px.line(folds,x='outer_fold',y='log_loss',color='arm',markers=True),width='stretch')
    selections = json.loads((root/'outer_selections.json').read_text())
    st.subheader('Choices frozen before each outer window')
    st.dataframe(pd.DataFrame([{k:s[k] for k in ['outer_fold','train_target_end','test_start','test_end','selected_arm']} for s in selections]))
    st.subheader('Probability calibration')
    chosen = st.multiselect('Calibration arms', arms,
              [a for a in ['prior','prior_recent','nested_selector','logistic_price_sigmoid','boosting_price_options_sigmoid'] if a in arms])
    figure = go.Figure(go.Scatter(x=[0,1],y=[0,1],mode='lines',name='Perfect calibration'))
    for arm in chosen:
        cal = metrics['groups'][arm]['calibration']
        figure.add_trace(go.Scatter(x=cal['mean_forecast'],y=cal['observed_frequency'],
                                   mode='lines+markers',name=arm,
                                   text=[f'{n} observations' for n in cal['counts']]))
    st.plotly_chart(figure,width='stretch')
    st.caption('Five fixed probability bins; empty bins omitted. Log loss and Brier score measure both calibration and discrimination.')
    arm = st.selectbox('Forward probability history',arms,index=arms.index('nested_selector'))
    st.line_chart(probabilities[list(dict.fromkeys([arm,'prior']))])
    st.subheader('Frozen candidate for prospective testing')
    future = json.loads((root/'frozen_future_specification.json').read_text())
    st.json({k:future[k] for k in ['selected_arm','choice','selection_basis','frozen_at_utc',
                                  'training_label_end','requires_new_data_after_freeze']})
    st.caption('This choice uses a separate final inner search on available history, not the pooled outer ranking. Prospective scoring requires completed-session inputs after the freeze; earlier inputs in the live view are labeled research-only.')
