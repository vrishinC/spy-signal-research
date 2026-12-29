"""Streamlit's independently refreshing SPY feed and frozen daily forecast."""
import json
from pathlib import Path
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from .intraday import current_prediction, probability_up
from .live import LiveService, TZ
from .nexus_live import LiveDataError, MarketDataClient


@st.cache_resource
def get_client(project):
    return MarketDataClient(project)


@st.cache_resource
def get_service(run):
    project = str(Path(__file__).resolve().parents[1])
    return LiveService(run, get_client(project), project_root=project, refresh_seconds=55)


def stamp(value):
    return pd.Timestamp(value).tz_convert(TZ).strftime('%b %d, %Y %I:%M:%S %p ET') if value else 'Not yet fetched'


@st.cache_data
def get_intraday_model(path):
    return json.loads(Path(path).read_text())


def indicator_chart(prices, probabilities, latest=None, view_revision='intraday'):
    """Align the model output with SPY prices on one interactive chart."""
    figure = make_subplots(
        rows=2, cols=1, shared_xaxes=True,
        row_heights=[.68, .32], vertical_spacing=.06,
    )
    if not prices.empty:
        figure.add_trace(go.Scatter(
            x=prices.index, y=prices, name='SPY price', mode='lines',
            line=dict(color='#0891b2', width=2),
            hovertemplate='SPY: $%{y:,.2f}<extra></extra>',
        ), row=1, col=1)
    if not probabilities.empty:
        figure.add_trace(go.Scatter(
            x=probabilities.index, y=probabilities, name='P(close above open)',
            mode='lines', line=dict(color='#8b5cf6', width=2.5),
            hovertemplate='P(close above open): %{y:.1%}<extra></extra>',
        ), row=2, col=1)
    if latest:
        as_of = pd.Timestamp(latest['as_of']).tz_convert(TZ)
        probability = latest['probability_up']
        figure.add_trace(go.Scatter(
            x=[as_of], y=[latest['price']], mode='markers',
            marker=dict(color='#8b5cf6', size=10), showlegend=False,
            hovertemplate=f"SPY: $%{{y:,.2f}}<br>P(close above open): {probability:.1%}<extra></extra>",
        ), row=1, col=1)
        figure.add_trace(go.Scatter(
            x=[as_of], y=[probability], mode='markers',
            marker=dict(color='#8b5cf6', size=10), showlegend=False,
            hovertemplate='Latest forecast: %{y:.1%}<extra></extra>',
        ), row=2, col=1)
    figure.add_hline(y=.5, line_dash='dot', line_color='#94a3b8', row=2, col=1)
    if probabilities.empty:
        figure.add_annotation(
            x=.5, y=.78, xref='x2 domain', yref='y2 domain', showarrow=False,
            text='Indicator appears when regular-session inputs are available',
        )
    figure.update_yaxes(title_text='SPY ($)', row=1, col=1)
    figure.update_yaxes(title_text='P(close above open)', tickformat='.0%', range=[0, 1], row=2, col=1)
    figure.update_xaxes(type='date')
    figure.update_xaxes(title_text='New York time', row=2, col=1)
    if probabilities.empty and not prices.empty:
        # Give the empty indicator panel the same date extent as the price panel.
        figure.add_trace(go.Scatter(
            x=[prices.index[0], prices.index[-1]], y=[.5, .5],
            opacity=0, hoverinfo='skip', showlegend=False,
        ), row=2, col=1)
    figure.update_layout(
        height=620, margin=dict(l=15, r=15, t=25, b=15),
        hovermode='x unified', hoversubplots='axis',
        legend=dict(orientation='h'), uirevision=view_revision,
    )
    return figure


def intraday_series(quote, now, model=None, session=None, latest=None):
    """Plot five-minute closes at availability time and score completed bars."""
    prices = pd.Series(dtype=float)
    probabilities = pd.Series(dtype=float)
    bars = pd.DataFrame(quote.get('bars', []))
    if bars.empty:
        return prices, probabilities

    starts = pd.DatetimeIndex(pd.to_datetime(bars.time, utc=True)).tz_convert(TZ)
    five_minute = quote['interval'] == '5min'
    ends = starts + pd.Timedelta(minutes=5) if five_minute else starts
    closes = bars.close.to_numpy()
    complete = ends <= now
    prices = pd.Series(closes[complete], index=ends[complete], dtype=float)
    if model and session and five_minute:
        opened, closed = session
        regular = (starts >= opened) & (ends < closed) & complete
        anchors = closes[(starts == opened) & complete]
        if anchors.size:
            probabilities = pd.Series(
                [probability_up(model, price, float(anchors[0]), (closed-at).total_seconds()/60)
                 for at, price in zip(ends[regular], closes[regular])],
                index=ends[regular], dtype=float,
            )
    if quote.get('last_at'):
        quote_at = pd.Timestamp(quote['last_at']).tz_convert(TZ)
        if quote_at <= now:
            prices.loc[quote_at] = quote['last_price']
    if latest:
        as_of = pd.Timestamp(latest['as_of']).tz_convert(TZ)
        probabilities.loc[as_of] = latest['probability_up']
    return prices.sort_index(), probabilities.sort_index()


def live_chart(state, view, intraday_prediction=None, *, model=None, now=None):
    quote = state.get('intraday') or {}
    if view == 'Intraday prices':
        now = pd.Timestamp.now(tz='UTC') if now is None else now
        session = state.get('regular_session')
        session = tuple(map(pd.Timestamp, session)) if session else None
        prices, probabilities = intraday_series(quote, now, model, session, intraday_prediction)
        return indicator_chart(
            prices, probabilities, intraday_prediction,
            view_revision=str(now.tz_convert(TZ).date()),
        )

    figure = go.Figure()
    forecast = state.get('forecast') or {}
    bars = pd.DataFrame(state.get('daily_bars', []))
    if not bars.empty:
        figure.add_trace(go.Candlestick(x=bars.date, open=bars.open, high=bars.high,
                                       low=bars.low, close=bars.close, name='Completed daily SPY'))
    if forecast and not bars.empty:
        probability = forecast['probability_up']
        figure.add_trace(go.Scatter(x=[forecast['target_date']], y=[bars.close.iloc[-1]],
            mode='markers+text', name='Next-session forecast',
            marker=dict(symbol='triangle-up' if probability > .5 else 'triangle-down',
                        color='#16a34a' if probability > .5 else '#dc2626', size=16),
            text=[f"P(up) {probability:.1%}"], textposition='top center',
            hovertemplate=f"Target: {forecast['target_date']}<br>Input: {forecast['feature_date']}<br>P(up): {probability:.1%}<br>Marker placed at last completed close, not a price target.<extra></extra>"))
    if quote:
        figure.add_hline(y=quote['last_price'], line_dash='dot', line_color='#2563eb',
                        annotation_text=f"Last quote ${quote['last_price']:.2f}")
    figure.update_layout(height=530, margin=dict(l=15,r=15,t=35,b=15),
                          xaxis_rangeslider_visible=False, yaxis_title='SPY ($)',
                          legend=dict(orientation='h'))
    return figure


def render_live(root):
    st.subheader('Live SPY and intraday forecast')
    auto = st.checkbox('Auto-refresh live SPY every 60 seconds', value=True,
                       help='Refreshes while this dashboard session is open. Uncheck to pause requests; Refresh now still works.')
    st.caption('NexusTrade prices refresh independently of the saved historical study. Feed delays and exchange closures still apply.')

    @st.fragment(run_every=60 if auto else None)
    def feed():
        manual = st.button('Refresh SPY now')
        view = st.radio('Live chart view', ['Intraday prices', 'Daily candles + latest forecast'], horizontal=True)
        try:
            service = get_service(str(Path(root).resolve()))
            with st.spinner('Checking the SPY feed…'):
                state = service.poll(force=manual) if auto or manual else dict(service.state)
        except (LiveDataError, OSError, ValueError, KeyError) as error:
            st.error(f'Live feed unavailable: {error}')
            return
        if not state:
            st.info('Live feed is paused. Click Refresh SPY now to fetch the latest available data.')
            return
        st.caption(f"Exchange: {state.get('market_state', 'unknown').replace('_',' ').upper()} · Last feed check: {stamp(state.get('checked_at'))}")
        for error in state.get('errors', []):
            st.warning(error)
        quote = state.get('intraday') or {}
        if quote:
            left, right = st.columns(2)
            left.metric('Latest available SPY price', f"${quote['last_price']:.2f}",
                        f"{quote['change_pct']:+.2f}% vs previous close" if quote.get('change_pct') is not None else None)
            right.metric('Quote session', str(quote.get('last_session', 'unknown')).replace('_',' ').title())
            age = max(0, (pd.Timestamp.now(tz='UTC')-pd.Timestamp(quote['last_at'])).total_seconds()/60)
            st.caption(f"Last trade: {stamp(quote['last_at'])} · Quote age: {age:.0f} minutes · Successful price fetch: {stamp(quote['fetched_at'])} · Series interval: {quote['interval']}")
            if state.get('market_state') == 'open' and age > 15:
                st.warning('Price is delayed or stale during the regular session. Check the last-trade timestamp.')
            elif state.get('market_state') == 'closed':
                st.info('The exchange is closed. Refresh checks for updates; the last available trade may stay unchanged.')
            if quote.get('fetched_at') != state.get('checked_at'):
                st.warning('Showing cached prices because this refresh did not return a valid new quote.')
        else:
            st.info('No live quote is available yet.')
        prediction, model = None, None
        daily_view = view == 'Daily candles + latest forecast'
        if not daily_view:
            prediction, model = render_intraday(root, state, quote)
        forecast = state.get('forecast')
        if daily_view and forecast:
            first, second = st.columns(2)
            first.metric(f"P(SPY up) — {forecast['target_date']}", f"{forecast['probability_up']:.1%}")
            second.metric('Completed daily input', forecast['feature_date'])
            st.caption(f"Target: {forecast['horizon']} · {forecast['target_status'].replace('_',' ')} · First issued: {stamp(forecast['issued_at_utc'])}")
            if forecast['model_is_constant_prior']:
                st.info('Active model: frozen historical prior. Its probability stays constant until an explicit refit. Live intraday prices do not change this daily forecast.')
            if not forecast['prospective_eligible']:
                st.warning('Research forecast; excluded from prospective scoring: '+ '; '.join(forecast['eligibility_notes'])+'.')
        elif daily_view:
            st.info('A current daily forecast is unavailable. The completed-session input or model requirements must be satisfied first.')
        st.plotly_chart(live_chart(state, view, prediction, model=model),
                        width='stretch', key='live_spy_chart')
        if daily_view:
            st.caption('Daily candles show completed sessions. The marker shows the next-session direction forecast at the last completed close.')
        else:
            st.caption('The indicator shows the probability that SPY closes above the regular-session open. '
                       'Earlier points are calculated from completed five-minute bars. The latest dot uses the fresh quote.')
            if model:
                render_replay(model)
    feed()


def render_intraday(root, state, quote):
    model_path = Path(root) / 'intraday_model.json'
    if not model_path.is_file():
        st.info('This experiment has no trained intraday model.')
        return None, None
    model = get_intraday_model(str(model_path.resolve()))
    now = pd.Timestamp.now(tz='UTC')
    session = state.get('regular_session')
    if session:
        prediction, message = current_prediction(model, quote, now, tuple(map(pd.Timestamp, session)))
    else:
        prediction, message = None, 'The intraday forecast runs during the regular session.'
    if prediction:
        st.metric('P(SPY closes above today’s open)', f"{prediction['probability_up']:.1%}")
        st.caption(f"Quote as of {stamp(prediction['as_of'])} · Session close {stamp(prediction['close_at'])}")
    else:
        st.info(message)
    return prediction, model


def render_replay(model):
    validation = model['validation']
    with st.expander('See a historical intraday forecast and validation results'):
        replay = pd.DataFrame(model['replay'])
        replay.index = pd.DatetimeIndex(pd.to_datetime(replay.as_of, utc=True)).tz_convert(TZ)
        st.caption(f"Historical replay for {model['validation_end']} using only earlier sessions for fitting.")
        chart = indicator_chart(replay.price, replay.probability, view_revision='replay')
        st.plotly_chart(chart, width='stretch', key='intraday_historical_replay')
        st.caption(
            f"Walk-forward log loss across {model['validation_sessions']} sessions was "
            f"{validation['intraday']['log_loss']:.3f} for the intraday model and "
            f"{validation['historical_prior']['log_loss']:.3f} for the expanding historical prior. "
            "Lower is better."
        )
