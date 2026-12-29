"""Fixed-unit equity exposure: open-to-close flat overnight; no options P&L."""
import numpy as np
import pandas as pd


def simulate(prob,returns,threshold=.55,long_short=True,cost_bps=2,slippage_bps=1,commission_bps=0):
    prob=np.asarray(prob,dtype=float); returns=np.asarray(returns,dtype=float)
    if len(prob)!=len(returns) or not np.isfinite(prob).all() or not np.isfinite(returns).all():
        raise ValueError('Finite aligned probabilities and returns required')
    if not .5<=threshold<=1 or min(cost_bps,slippage_bps,commission_bps)<0 or np.any((prob<0)|(prob>1)):
        raise ValueError('Invalid probability, threshold or cost')
    position=np.where(prob>=threshold,1,np.where(prob<=1-threshold,-1 if long_short else 0,0))
    # Both sides charged each session: every position is opened then closed.
    cost=np.abs(position)*2*(cost_bps+slippage_bps+commission_bps)/10000
    net=position*returns-cost
    equity=np.cumprod(1+net)
    peak=np.maximum.accumulate(np.r_[1.,equity])[1:]
    return pd.DataFrame({'position':position,'gross_return':position*returns,'cost':cost,
                         'net_return':net,'equity':equity,'drawdown':equity/peak-1})


def statistics(bt):
    r=bt.net_return.to_numpy(); active=bt.position.ne(0).to_numpy(); n=len(r)
    sd=np.std(r,ddof=1) if n>1 else 0
    downside=np.sqrt(np.mean(np.minimum(r,0)**2)) if n else 0
    gains=r[r>0].sum(); losses=-r[r<0].sum()
    total=float(bt.equity.iloc[-1]-1) if n else 0
    return {'total_return':total,'annualized_return':float((1+total)**(252/n)-1) if n and total>-1 else None,
            'sharpe_zero_rf':float(np.mean(r)/sd*np.sqrt(252)) if sd else None,
            'sortino_zero_rf':float(np.mean(r)/downside*np.sqrt(252)) if downside else None,
            'max_drawdown':float(bt.drawdown.min()) if n else None,
            'win_rate':float((r[active]>0).mean()) if active.any() else None,
            'profit_factor':float(gains/losses) if losses else None,
            'trade_count':int(active.sum()),'round_trip_turnover':float(2*np.abs(bt.position).sum()),
            'sum_cost_return_units':float(bt.cost.sum()),'sessions':n}


def evaluation_prices(prices, target_dates):
    """All underlying sessions between the first and last execution date."""
    dates=pd.DatetimeIndex(target_dates)
    if dates.empty or not dates.is_unique or not dates.is_monotonic_increasing:
        raise ValueError('Nonempty, unique, increasing target dates required')
    if not dates.isin(prices.index).all():
        raise ValueError('Target dates must exist in underlying prices')
    return prices.loc[dates[0]:dates[-1]]


def calendar_simulation(prob, target_dates, prices, **kwargs):
    """Flat overnight and on missing-signal sessions; index is execution date."""
    dates=pd.DatetimeIndex(target_dates)
    window=evaluation_prices(prices,dates)
    observed=prices.loc[dates]
    bt=simulate(prob,(observed.close/observed.open-1).to_numpy(),**kwargs)
    bt.index=dates
    bt=bt.reindex(window.index,fill_value=0)
    bt['signal_available']=bt.index.isin(dates)
    bt['equity']=(1+bt.net_return).cumprod()
    bt['drawdown']=bt.equity/np.maximum.accumulate(np.r_[1.,bt.equity])[1:]-1
    bt.index.name='execution_session'
    return bt


def buy_and_hold(prices, target_dates, cost_bps=2, slippage_bps=1, commission_bps=0):
    """Continuous daily close marking, from first execution open to last close."""
    window=evaluation_prices(prices,target_dates)
    costs=np.asarray([cost_bps,slippage_bps,commission_bps],dtype=float)
    if not np.isfinite(costs).all() or (costs<0).any():
        raise ValueError('Finite nonnegative costs required')
    gross=window.close.pct_change(fill_method=None)
    gross.iloc[0]=window.close.iloc[0]/window.open.iloc[0]-1
    bt=pd.DataFrame({'position':1.,'gross_return':gross,'cost':0.},index=window.index)
    one_way=costs.sum()/10000
    bt.iloc[0,bt.columns.get_loc('cost')]+=one_way
    bt.iloc[-1,bt.columns.get_loc('cost')]+=one_way
    bt['net_return']=bt.gross_return-bt.cost
    bt['gross_equity']=(1+bt.gross_return).cumprod()
    bt['equity']=(1+bt.net_return).cumprod()
    bt['drawdown']=bt.equity/np.maximum.accumulate(np.r_[1.,bt.equity])[1:]-1
    bt.index.name='execution_session'
    return bt
