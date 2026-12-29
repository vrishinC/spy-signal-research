"""Validated inputs and auditable local Parquet snapshots."""
import hashlib
import json
from pathlib import Path
import pandas as pd
from direction_model import read_prices


def validate_sessions(frame, calendar='NYSE', start=None, end=None, as_of=None):
    """Reject missing/extra or unfinished sessions before next-row labeling.

    Bounds default to the supplied span; explicit bounds also detect missing
    leading/trailing sessions. Dates are exchange-session labels, not instants.
    """
    import pandas_market_calendars as mcal
    if frame.empty:
        raise ValueError('Prices contain no sessions')
    dates=frame.index
    if dates.tz is not None or not dates.equals(dates.normalize()):
        raise ValueError('Use timezone-naive exchange session dates')
    schedule=mcal.get_calendar(calendar).schedule(
        start_date=start if start is not None else dates.min(),
        end_date=end if end is not None else dates.max())
    expected=schedule.index
    missing=expected.difference(dates); extra=dates.difference(expected)
    if len(missing) or len(extra):
        fmt=lambda values: ', '.join(d.strftime('%Y-%m-%d') for d in values[:8])
        raise ValueError(f'Exchange calendar {calendar}: missing sessions [{fmt(missing)}]; '
                         f'non-session/out-of-range dates [{fmt(extra)}]')
    now=pd.Timestamp.now(tz='UTC') if as_of is None else pd.Timestamp(as_of)
    if now.tzinfo is None:
        raise ValueError('as_of must include a timezone')
    if schedule.empty or (schedule.market_close > now).any():
        raise ValueError('Prices include an unfinished exchange session')
    frame.attrs['calendar_audit']={'calendar':calendar,'sessions':len(expected),
        'start':str(expected.min().date()),'end':str(expected.max().date()),
        'checked_at_utc':now.tz_convert('UTC').isoformat(),
        'bounds':'explicit' if start is not None or end is not None else 'supplied_span'}
    return frame


def load_prices(path, calendar=None, start=None, end=None, as_of=None):
    path=Path(path)
    if path.suffix=='.parquet':
        frame=pd.read_parquet(path)
        if 'date' not in frame: frame=frame.reset_index()
        # Reuse identical validation for both storage formats without a temporary file.
        from io import StringIO
        result=read_prices(StringIO(frame.to_csv(index=False)))
    else:
        result=read_prices(path)
    if calendar:
        validate_sessions(result,calendar,start,end,as_of)
    return result


def snapshot(frame, source, destination, kind, symbol):
    destination=Path(destination)
    destination.parent.mkdir(parents=True,exist_ok=True)
    frame.to_parquet(destination)
    source=Path(source)
    manifest={'schema_version':1,'kind':kind,'symbol':symbol,'rows':len(frame),
              'source':str(source),'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
              'stored_at_utc':pd.Timestamp.now(tz='UTC').isoformat(),
              'columns':{c:str(t) for c,t in frame.dtypes.items()},
              'start':str(frame.index.min()),'end':str(frame.index.max()),
              'missing':frame.isna().sum().to_dict(),
              'calendar_audit':frame.attrs.get('calendar_audit',{'status':'not_checked'}),
              'availability':'user must verify point-in-time publication and price basis'}
    destination.with_suffix('.manifest.json').write_text(json.dumps(manifest,indent=2,default=int)+'\n')
    return manifest
