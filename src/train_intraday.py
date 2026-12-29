"""Fit the live SPY model and validate it on expanding chronological windows."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pandas_market_calendars as mcal
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, brier_score_loss, log_loss
from sklearn.preprocessing import StandardScaler

from src.intraday import price_signal, probability_up


def load_rows(history, daily_path):
    daily = pd.read_csv(daily_path, index_col='date')
    paths = sorted(history.glob('*.json'))
    schedule = mcal.get_calendar('NYSE').schedule(paths[0].stem, paths[-1].stem)
    rows = []
    for path in paths:
        day = path.stem
        snapshot = json.loads(path.read_text())
        if snapshot['seriesInterval'] != '5min' or snapshot['includeExtendedHours']:
            raise ValueError(f'Expected regular-session five-minute samples for {day}')
        instrument = next(item for item in snapshot['instruments'] if item['symbol'] == 'SPY')
        session = schedule.loc[day]
        bars = pd.DataFrame(instrument['series'])
        starts = pd.DatetimeIndex(pd.to_datetime(bars.time, utc=True))
        expected = pd.date_range(session.market_open, session.market_close, freq='5min', inclusive='left')
        if not starts.equals(expected) or not np.isfinite(bars.close).all() or (bars.close <= 0).any():
            raise ValueError(f'Incomplete or invalid SPY bars for {day}')
        official = daily.loc[day]
        if not np.isclose(official.close, official.unadjusted_close, rtol=0, atol=1e-8):
            raise ValueError(f'Inconsistent SPY price basis for {day}')
        label = int(official.close > official.open)
        anchor = float(bars.close.iloc[0])
        # A bucket's close is available only after its full five minutes elapse.
        # Exclude the final bar, which is only known when the target is resolved.
        for started, price in zip(starts[:-1], bars.close.iloc[:-1]):
            as_of = started + pd.Timedelta(minutes=5)
            left = (session.market_close-as_of).total_seconds() / 60
            rows.append({'day': day, 'as_of': as_of.isoformat(), 'price': float(price),
                         'anchor': anchor, 'minutes_left': left,
                         'signal': price_signal(price, anchor, left), 'label': label})
    return pd.DataFrame(rows)


def fit(frame):
    weights = 1 / frame.groupby('day').day.transform('size').to_numpy()
    weights *= len(weights) / weights.sum()
    x = frame[['signal']].to_numpy()
    scaler = StandardScaler().fit(x, sample_weight=weights)
    reg = LogisticRegression().fit(scaler.transform(x), frame.label, sample_weight=weights)
    coefficient = float(reg.coef_[0, 0] / scaler.scale_[0])
    return {'coefficient': coefficient, 'intercept': float(reg.intercept_[0]-coefficient*scaler.mean_[0])}


def scores(frame, estimates):
    weights = 1 / frame.groupby('day').day.transform('size')
    return {'log_loss': float(log_loss(frame.label, estimates, sample_weight=weights, labels=[0, 1])),
            'brier': float(brier_score_loss(frame.label, estimates, sample_weight=weights, pos_label=1)),
            'accuracy': float(accuracy_score(frame.label, np.asarray(estimates) >= .5, sample_weight=weights))}


def train(history, daily):
    frame = load_rows(history, daily)
    days = frame.day.unique()
    if len(days) < 60:
        raise ValueError('At least 60 complete sessions are needed.')
    start = len(days) * 3 // 4
    validated = []
    for offset in range(start, len(days), 5):
        training = frame.loc[frame.day < days[offset]]
        test = frame.loc[frame.day.isin(days[offset:offset+5])].copy()
        model = fit(training)
        test['probability'] = [probability_up(model, row.price, row.anchor, row.minutes_left)
                               for row in test.itertuples()]
        test['prior'] = training.groupby('day').label.first().mean()
        validated.append(test)
    evaluated = pd.concat(validated)
    replay = evaluated.loc[evaluated.day == days[-1], ['as_of', 'price', 'probability']]
    return {**fit(frame), 'version': 1, 'trained_from': days[0], 'trained_through': days[-1],
            'training_sessions': len(days), 'validation_sessions': len(days)-start,
            'validation_start': days[start], 'validation_end': days[-1],
            'validation': {'intraday': scores(evaluated, evaluated.probability),
                           'historical_prior': scores(evaluated, evaluated.prior)},
            'replay': replay.to_dict('records')}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ('history', 'daily', 'output'):
        parser.add_argument(argument, type=Path)
    args = parser.parse_args()
    output = train(args.history, args.daily)
    args.output.write_text(json.dumps(output, indent=2, allow_nan=False)+'\n')
    print(json.dumps({key: value for key, value in output.items() if key != 'replay'}, indent=2))
