import numpy as np
from direction_model import probability


def forecast(bundle,frame):
    cols=bundle['features']; latest=frame.iloc[[-1]]
    if latest.target.notna().iloc[0]:
        return {'status':'no_unlabeled_latest_session'}
    prob=float(probability(bundle['model'],latest[cols])[0]); threshold=bundle['threshold']
    # A local probability sensitivity, holding other features fixed at training medians.
    # This is an intervention on the model, not a causal market effect or SHAP.
    impacts={}
    for col in cols:
        altered=latest[cols].copy(); altered[col]=bundle['training_medians'].get(col,0)
        impacts[col]=prob-float(probability(bundle['model'],altered)[0])
    top=sorted(impacts.items(),key=lambda x:abs(x[1]),reverse=True)[:10]
    return {'status':'research_only','feature_date':str(latest.index[0].date()),
            'probability_up':prob,'probability_down_or_flat':1-prob,
            'signal':'bullish' if prob>=threshold else 'bearish' if prob<=1-threshold else 'neutral',
            'threshold':threshold,
            'patterns':[c for c in frame if c.startswith('pattern_') and latest[c].iloc[0]==1],
            'regime':[c for c in frame if c.startswith('regime_') and latest[c].iloc[0]==1],
            'median_replacement_probability_sensitivity':dict(top)}
