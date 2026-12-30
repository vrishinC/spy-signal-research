"""Transparent pattern heuristics. Presence is a hypothesis, not a validated signal.

Pivots require k bars on BOTH sides and are first exposed at i+k. Pattern
completion is the current session: past rows are never retroactively changed.
"""
from dataclasses import dataclass
import numpy as np
import pandas as pd

@dataclass(frozen=True)
class PatternConfig:
    lookback: int = 40
    confirmation: int = 3
    tolerance: float = .015
    volume_threshold: float = 1.2


def patterns(p, config=PatternConfig()):
    w,k,tol = config.lookback,config.confirmation,config.tolerance
    if w < 10 or k < 1 or tol <= 0:
        raise ValueError('Invalid pattern parameters')
    if not p.index.is_unique or not p.index.is_monotonic_increasing:
        raise ValueError("Expected unique chronological bars")
    h,l,c = p.high,p.low,p.close
    f = pd.DataFrame(index=p.index)
    resistance, support = h.shift().rolling(w).max(), l.shift().rolling(w).min()
    f['support_distance'] = c/support-1
    f['resistance_distance'] = c/resistance-1
    f['range_breakout'] = (c>resistance).astype(float)
    f['range_breakdown'] = (c<support).astype(float)
    f['gap'] = p.open/c.shift()-1
    relvol = p.volume/p.volume.rolling(20).mean().replace(0,np.nan)
    f['volume_confirmation'] = (relvol>=config.volume_threshold).astype(float)
    f['breakout_strength'] = (c-resistance)/c
    f['failed_breakout'] = ((h>resistance)&(c<resistance)).astype(float)
    f['failed_breakdown'] = ((l<support)&(c>support)).astype(float)
    f['retest'] = ((f.range_breakout.shift().rolling(5).max()==1)&((l/resistance-1).abs()<=tol)&(c>=resistance)).astype(float)
    names = ['higher_highs','higher_lows','lower_highs','lower_lows','double_top','double_bottom',
             'head_shoulders','inverse_head_shoulders','ascending_triangle','descending_triangle',
             'symmetrical_triangle','rising_wedge','falling_wedge','bull_flag','bear_flag',
             'trendline_break_up','trendline_break_down','triple_top','triple_bottom']
    for name in names: f[name]=0.
    for name in ['high_slope','low_slope','trend_slope','last_swing_high','last_swing_low','pattern_age']:
        f[name]=np.nan
    highs,lows=[],[]
    for i in range(len(p)):
        j=i-k
        if j>=k:
            if h.iloc[j]>h.iloc[j-k:j].max() and h.iloc[j]>=h.iloc[j+1:i+1].max(): highs.append((j,float(h.iloc[j])))
            if l.iloc[j]<l.iloc[j-k:j].min() and l.iloc[j]<=l.iloc[j+1:i+1].min(): lows.append((j,float(l.iloc[j])))
        hs=[x for x in highs if x[0]>=i-w]
        ls=[x for x in lows if x[0]>=i-w]
        date=p.index[i]
        if hs: f.loc[date,'last_swing_high']=hs[-1][1]/c.iloc[i]-1
        if ls: f.loc[date,'last_swing_low']=ls[-1][1]/c.iloc[i]-1
        if hs or ls: f.loc[date,'pattern_age']=i-max(x[0]+k for x in hs+ls)
        if i<w: continue
        window=c.iloc[i-w+1:i+1].to_numpy()
        f.loc[date,'trend_slope']=np.polyfit(np.arange(w), window/window[-1],1)[0]
        for points,prefix in [(hs,'high'),(ls,'low')]:
            if len(points)>=2:
                a,b=points[-2:]
                slope=(b[1]-a[1])/(b[0]-a[0])/c.iloc[i]
                f.loc[date,prefix+'_slope']=slope
                f.loc[date,('higher_' if b[1]>a[1] else 'lower_')+('highs' if prefix=='high' else 'lows')]=1
                level=b[1]+(b[1]-a[1])/(b[0]-a[0])*(i-b[0])
                f.loc[date,'trendline_break_'+('up' if prefix=='high' else 'down')]=float(c.iloc[i]>level if prefix=='high' else c.iloc[i]<level)
                # Tops/bottoms require a confirmed intervening opposite pivot and a neckline break.
                between=[x[1] for x in (ls if prefix=='high' else hs) if a[0]<x[0]<b[0]]
                if between and abs(b[1]/a[1]-1)<=tol:
                    f.loc[date,'double_top' if prefix=='high' else 'double_bottom']=float(c.iloc[i]<min(between) if prefix=='high' else c.iloc[i]>max(between))
            if len(points)>=3:
                a,b,d=points[-3:]
                between=[x[1] for x in (ls if prefix=='high' else hs) if a[0]<x[0]<d[0]]
                shoulders=abs(d[1]/a[1]-1)<=tol
                head=(b[1]>max(a[1],d[1])*(1+tol) if prefix=='high' else b[1]<min(a[1],d[1])*(1-tol))
                opposite = ls if prefix == 'high' else hs
                separated = (any(a[0] < x[0] < b[0] for x in opposite)
                             and any(b[0] < x[0] < d[0] for x in opposite))
                if separated and shoulders and abs(b[1]/a[1]-1) <= tol:
                    f.loc[date,'triple_top' if prefix=='high' else 'triple_bottom'] = float(
                        c.iloc[i] < min(between) if prefix=='high' else c.iloc[i] > max(between))
                if shoulders and head and len(between)>=2:
                    f.loc[date,'head_shoulders' if prefix=='high' else 'inverse_head_shoulders']=float(c.iloc[i]<min(between) if prefix=='high' else c.iloc[i]>max(between))
        sh,sl=f.loc[date,['high_slope','low_slope']]
        flat=tol/w
        if np.isfinite(sh) and np.isfinite(sl):
            f.loc[date,'ascending_triangle']=float(abs(sh)<flat and sl>flat)
            f.loc[date,'descending_triangle']=float(sh<-flat and abs(sl)<flat)
            f.loc[date,'symmetrical_triangle']=float(sh<-flat and sl>flat)
            f.loc[date,'rising_wedge']=float(sl>sh>flat)
            f.loc[date,'falling_wedge']=float(sh<sl<-flat)
        # The pole requires twenty previous bars even with a shorter pivot window.
        if i < 20:
            continue
        recent=c.iloc[i-9:i+1].to_numpy()
        slope=np.polyfit(np.arange(10),recent/recent[-1],1)[0]
        pole=c.iloc[i-10]/c.iloc[i-20]-1
        f.loc[date,'bull_flag']=float(pole>.04 and -.003<slope<0 and recent.max()/recent.min()-1<abs(pole))
        f.loc[date,'bear_flag']=float(pole<-.04 and 0<slope<.003 and recent.max()/recent.min()-1<abs(pole))
    f.loc[f.index[:20], ['bull_flag', 'bear_flag']] = np.nan
    f['pennant'] = ((f.symmetrical_triangle > 0) & (c.shift(10)/c.shift(20)-1).abs().gt(.04)).astype(float)
    f.loc[f.index[:20], 'pennant'] = np.nan
    f['trend_channel'] = ((f.high_slope-f.low_slope).abs().lt(tol/w)
                          & (f.high_slope*f.low_slope > 0)).astype(float)
    # Divide the trailing window into rim, trough, rim and handle.
    q = w//4
    left = c.shift(3*q+1).rolling(w-3*q).max()
    trough = c.shift(2*q+1).rolling(q).min()
    right = c.shift(q+1).rolling(q).max()
    handle = c.shift().rolling(q)
    f['cup_handle'] = (((left/right-1).abs() <= tol) & (trough < left*(1-2*tol))
                       & (handle.min() > (trough+right)/2) & (handle.min() < right)
                       & (handle.max() <= right) & (c > np.maximum(left,right))).astype(float)
    f['consolidation'] = ((h.rolling(w).max()/l.rolling(w).min()-1) < 2*tol).astype(float)
    f['trend_reversal'] = ((c.shift(q).pct_change(w-q,fill_method=None)
                           * c.pct_change(q,fill_method=None) < -(tol**2))).astype(float)
    f['gap_continuation'] = (f.gap*(c-p.open)>0).astype(float)
    f['gap_reversal'] = (f.gap*(c-p.open)<0).astype(float)
    body = (c-p.open).abs()
    upper = h-np.maximum(c,p.open)
    lower = np.minimum(c,p.open)-l
    f['upper_wick_body'] = upper/body.replace(0,np.nan)
    f['lower_wick_body'] = lower/body.replace(0,np.nan)
    f['doji'] = ((h>l) & (body <= .1*(h-l))).astype(float)
    f['hammer'] = ((body>0) & (lower>=2*body) & (upper<=body)).astype(float)
    f['shooting_star'] = ((body>0) & (upper>=2*body) & (lower<=body)).astype(float)
    f['bullish_engulfing'] = ((c>p.open) & (c.shift()<p.open.shift()) &
                              (c>=p.open.shift()) & (p.open<=c.shift())).astype(float)
    f['bearish_engulfing'] = ((c<p.open) & (c.shift()>p.open.shift()) &
                              (c<=p.open.shift()) & (p.open>=c.shift())).astype(float)
    f['inside_bar'] = ((h<h.shift()) & (l>l.shift())).astype(float)
    f['outside_bar'] = ((h>h.shift()) & (l<l.shift())).astype(float)
    f['volume_confirmation'] = f.volume_confirmation.where(relvol.notna())
    # Warm-up values are unknown rather than a negative pattern finding.
    f.iloc[:w]=np.nan
    return f
