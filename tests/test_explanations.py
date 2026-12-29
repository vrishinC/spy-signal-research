import unittest
import numpy as np
import pandas as pd
from scipy.special import expit
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from src.explain import explain

class ExplanationTests(unittest.TestCase):
    def test_linear_shap_reconstructs_probability(self):
        x=pd.DataFrame({'a':np.arange(60.),'b':np.sin(np.arange(60.))})
        model=make_pipeline(SimpleImputer(),StandardScaler(),LogisticRegression()).fit(x,(x.a>30).astype(int))
        result=explain({'model':model,'features':['a','b']},x,x.iloc[[-1]])
        self.assertAlmostEqual(expit(result['base_value']+sum(result['effects'].values())),model.predict_proba(x.iloc[[-1]])[0,1])
