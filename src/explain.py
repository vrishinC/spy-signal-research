"""Local SHAP attribution in the final estimator's native output space."""
import numpy as np
import shap


def explain(bundle,training,latest):
    pipeline=bundle['model']; cols=bundle['features']
    transform=pipeline[:-1]; estimator=pipeline.steps[-1][1]
    background=transform.transform(training[cols].tail(100))
    sample=transform.transform(latest[cols])
    if hasattr(estimator,'coef_'):
        explainer=shap.LinearExplainer(estimator,background)
        output_space='log_odds'
    else:
        explainer=shap.TreeExplainer(estimator)
        output_space='native_tree_output (probability for sklearn forest, raw margin for boosters)'
    explanation=explainer(sample)
    values=np.asarray(explanation.values)
    base=np.asarray(explanation.base_values)
    if values.ndim==3:
        values=values[:,:,1]; base=base[:,1]
    effects=dict(zip(cols,values[0].astype(float)))
    return {'output_space':output_space,'base_value':float(base.ravel()[0]),
            'effects':dict(sorted(effects.items(),key=lambda pair:abs(pair[1]),reverse=True)),
            'note':'Final model attribution; observational inputs, not causal market effects.'}
