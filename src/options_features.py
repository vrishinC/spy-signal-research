"""Eligible-chain features. Unsigned activity is never called buying/selling."""
import numpy as np
from direction_model import chain_features,eligible_chain


def options_features(path,p):
    d=eligible_chain(path,p)
    f=chain_features(path,p,eligible=d)
    f['iv_minus_realized']=f.atm_iv_30-p.close.pct_change(fill_method=None).rolling(20).std()*np.sqrt(252)
    f['put_call_imbalance']=-np.tanh(f.log_put_call_volume/2)
    # Advanced activity requires contract-level coverage, not zero-filled Greeks/OI.
    for low,high in [(7,21),(22,60)]:
        g=d.loc[(d.expiration-d.date).dt.days.between(low,high)]
        totals=g.groupby('date').volume.sum(min_count=1).reindex(p.index)
        f[f'volume_surprise_{low}_{high}']=totals/totals.shift().rolling(20,min_periods=10).median().replace(0,np.nan)
        for greek in ['delta','gamma']:
            if greek in g:
                # Require every eligible row to have the Greek before aggregating.
                values=g[greek]*g.volume
                aggregate=values.groupby(g.date).sum(min_count=1)
                complete=g[greek].notna().groupby(g.date).all()
                f[f'{greek}_weighted_activity_{low}_{high}']=aggregate.where(complete).reindex(p.index)
    if 'transaction_count' in d:
        complete=d.transaction_count.notna().groupby(d.date).all()
        f['transaction_count']=d.groupby('date').transaction_count.sum(min_count=1).where(complete).reindex(p.index)
    return f.replace([np.inf,-np.inf],np.nan)
