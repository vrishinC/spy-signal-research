"""Development-only exploratory statistics; bootstrap p-values are approximate."""
import numpy as np
import pandas as pd
from scipy.stats import pearsonr,spearmanr
from sklearn.feature_selection import mutual_info_classif
from sklearn.impute import SimpleImputer


def bh_adjust(p):
    p=np.asarray(p,dtype=float); order=np.argsort(p); n=len(p)
    result=np.empty(n)
    result[order]=np.minimum(1,np.minimum.accumulate((p[order]*n/np.arange(1,n+1))[::-1])[::-1])
    return result


def analyze(dev,cols,seed=42,draws=500,block=21):
    cols=[c for c in cols if dev[c].notna().sum()>30 and dev[c].nunique()>1]
    if not cols: return pd.DataFrame(),pd.DataFrame()
    y=dev.target.astype(int)
    x=SimpleImputer(strategy='median').fit_transform(dev[cols])
    mi=mutual_info_classif(x,y,random_state=seed)
    rng=np.random.default_rng(seed); rows=[]
    for col,info in zip(cols,mi):
        data=dev[[col,'target']].dropna(); a=data[col].to_numpy(); b=data.target.to_numpy(); n=len(a)
        corr=float(pearsonr(a,b).statistic)
        boots=[]
        length=min(block,n)
        for _ in range(draws):
            starts=rng.integers(0,n-length+1,int(np.ceil(n/length)))
            idx=(starts[:,None]+np.arange(length)).ravel()[:n]
            if np.std(a[idx])>0 and np.std(b[idx])>0: boots.append(np.corrcoef(a[idx],b[idx])[0,1])
        interval=np.quantile(boots,[.025,.975]) if boots else [np.nan,np.nan]
        pval=(1+sum(abs(v-corr)>=abs(corr) for v in boots))/(len(boots)+1)
        row={'feature':col,'pearson_point_biserial':corr,'spearman':float(spearmanr(a,b).statistic),
             'mi':float(info),'ci_low':interval[0],'ci_high':interval[1],'bootstrap_p_approx':pval,
             'n':n,'p_up_above_median':float(data.loc[data[col]>data[col].median(),'target'].mean())}
        for lag in (1,5): row[f'lag_{lag}_correlation']=dev[col].shift(lag).corr(dev.target)
        row['rolling_corr_126_latest']=dev[col].rolling(126,min_periods=60).corr(dev.target).iloc[-1]
        for i,part in enumerate([data.iloc[idx] for idx in np.array_split(np.arange(len(data)),3)]):
            row[f'period_{i+1}_corr']=part[col].corr(part.target)
        rows.append(row)
    result=pd.DataFrame(rows)
    result['bh_q_approx']=bh_adjust(result.bootstrap_p_approx)
    return result,dev[cols].corr()
