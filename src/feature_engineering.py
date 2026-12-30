import numpy as np
import pandas as pd
from direction_model import PRICE,price_features,vix_features
from .data_loader import load_prices
from .technical_indicators import indicators
from .chart_patterns import patterns,PatternConfig
from .market_regimes import regimes
from .options_features import options_features


def build(prices,chain=None,vix=None,config=None):
    config=config or {}
    calendar=config.get('exchange_calendar')
    p=load_prices(prices,calendar,config.get('price_start'),config.get('price_end'))
    return build_frame(p, chain, vix, config)


def build_frame(p, chain=None, vix=None, config=None):
    """Common historical and live transformations on validated sessions."""
    config=config or {}
    calendar=config.get("exchange_calendar")
    base=price_features(p)
    if config.get('target','open_to_close')=='close_to_close':
        base['next_return']=p.close.shift(-1)/p.close-1
        base['target']=np.where(base.next_return.notna(),(base.next_return>0).astype(float),np.nan)
    elif config.get('target','open_to_close')!='open_to_close':
        raise ValueError('Unknown target')
    chart=patterns(p,PatternConfig(config.get('pattern_lookback',40),config.get('swing_confirmation',3),config.get('pattern_tolerance',.015)))
    tech=indicators(p)
    regime=regimes(p)
    opt=pd.DataFrame(index=p.index)
    if chain:
        opt=options_features(chain,p)
        selected=config.get('options_feature_columns')
        if selected is not None:
            if not isinstance(selected,list) or not selected or len(set(selected))!=len(selected):
                raise ValueError('options_feature_columns must be a nonempty unique list')
            unknown=set(selected)-set(opt.columns)
            if unknown: raise ValueError(f'Unknown options features: {sorted(unknown)}')
            opt=opt[selected]
        lag=config.get('option_lag_sessions',0)
        if isinstance(lag,bool) or not isinstance(lag,int) or lag<0:
            raise ValueError('option_lag_sessions must be a nonnegative integer')
        # Shift on the complete underlying calendar, before matching eligible rows.
        opt=opt.shift(lag)
    if vix: opt=opt.join(vix_features(vix,p))
    context=pd.DataFrame(index=p.index)
    for symbol,path in config.get('context',{}).items():
        other=load_prices(path,calendar).close.reindex(p.index)
        # No forward fill; missing contextual sessions stay missing.
        r=other.pct_change(fill_method=None)
        context[symbol+'_return']=r
        context[symbol+'_corr60']=r.rolling(60).corr(p.close.pct_change(fill_method=None))
        context[symbol+'_momentum20']=other.pct_change(20,fill_method=None)
    features=base.join(chart.add_prefix('pattern_')).join(tech.add_prefix('technical_')).join(opt.add_prefix('options_')).join(regime.add_prefix('regime_')).join(context.add_prefix('context_'))
    groups={'A_baseline':PRICE,'B_patterns':list(chart.add_prefix('pattern_')),
            'C_technical':list(tech.add_prefix('technical_'))}
    if not opt.empty:
        groups['D_options']=list(opt.add_prefix('options_'))
        groups['E_combined']=PRICE+groups['B_patterns']+groups['C_technical']+groups['D_options']
        if config.get('price_options_comparison',False):
            groups['G_price_options']=PRICE+groups['D_options']
    combined=groups.get('E_combined',PRICE+groups['B_patterns']+groups['C_technical'])
    groups['F_regime_context']=combined+list(regime.add_prefix('regime_'))+list(context.add_prefix('context_'))
    requested=config.get('comparison_groups')
    if requested is not None:
        if (not isinstance(requested,list) or not requested or
            len(set(requested))!=len(requested) or 'A_baseline' not in requested):
            raise ValueError('comparison_groups must be unique and include A_baseline')
        unknown=set(requested)-set(groups)
        if unknown: raise ValueError(f'Unavailable comparison groups: {sorted(unknown)}')
        groups={name:groups[name] for name in requested}
    eligible=features[PRICE].notna().all(axis=1)
    if len(opt.columns): eligible &= opt.notna().any(axis=1)
    # Common dates across all comparisons. Missing feature values imputed in train only.
    return features.loc[eligible].replace([np.inf,-np.inf],np.nan),groups,p
