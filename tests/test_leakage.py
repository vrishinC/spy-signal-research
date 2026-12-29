import unittest
import numpy as np
from sklearn.model_selection import TimeSeriesSplit

class SplitTests(unittest.TestCase):
    def test_one_day_targets_purged(self):
        for tr,va in TimeSeriesSplit(n_splits=4,gap=1).split(np.arange(300)):
            self.assertLess(tr[-1]+1,va[0])

    def test_actual_holdout_training_labels_precede_predictions(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import direction_model as dm
        with tempfile.TemporaryDirectory() as tmp:
            prices,chain,vix=dm.demo_data(Path(tmp),n=300)
            frame,_=dm.build_features(prices,chain,vix)
            frame=frame.dropna(subset=['target'])
            start=int(len(frame)*.8); recorded=[]; original=dm.fit_one
            def record(model,training,cols):
                recorded.append(training.target_date.max())
                return original(model,training,cols)
            with patch.object(dm,'fit_one',side_effect=record):
                result=dm.holdout_predict(frame,start,dm.models()['logistic'],dm.PRICE,21)
            for boundary,known in zip(range(start,len(frame),21),recorded):
                self.assertLess(known,frame.index[boundary])
            self.assertEqual(len(result),len(frame)-start)
