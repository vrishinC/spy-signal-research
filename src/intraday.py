"""SPY regular-session direction from price movement and time to close."""
import math

import pandas as pd


def price_signal(price, opening_sample, minutes_left):
    """Scale the price move by the square root of the time remaining."""
    return 100 * math.log(price / opening_sample) / math.sqrt(max(minutes_left, 5) / 390)


def probability_up(model, price, opening_sample, minutes_left):
    signal = price_signal(price, opening_sample, minutes_left)
    log_odds = model['intercept'] + model['coefficient'] * signal
    return 1 / (1 + math.exp(-max(-35, min(35, log_odds))))


def current_prediction(model, quote, now, session):
    """Score fresh regular-session quotes anchored to a completed five-minute bar."""
    opened, closed = session
    if not opened <= now < closed:
        return None, 'The intraday forecast runs during the regular session.'
    anchor_ready = opened + pd.Timedelta(minutes=5)
    if now < anchor_ready:
        return None, 'Waiting for the first five-minute bar to complete.'
    if not quote or quote.get('last_session') != 'regular':
        return None, 'Waiting for a regular-session SPY quote.'
    as_of = pd.Timestamp(quote['last_at'])
    if not anchor_ready <= as_of < closed or not pd.Timedelta(0) <= now-as_of <= pd.Timedelta(minutes=5):
        return None, 'Waiting for a regular-session quote no more than five minutes old.'
    if quote['interval'] != '5min':
        return None, 'Waiting for the five-minute opening reference from NexusTrade.'
    anchor = next((bar['close'] for bar in quote['bars']
                   if pd.Timestamp(bar['time']) == opened), None)
    if anchor is None:
        return None, 'Waiting for the opening five-minute bar from NexusTrade.'
    minutes_left = (closed-as_of).total_seconds() / 60
    return {
        'probability_up': probability_up(model, quote['last_price'], anchor, minutes_left),
        'price': quote['last_price'],
        'opening_sample': anchor,
        'as_of': as_of.isoformat(),
        'close_at': closed.isoformat(),
    }, None
