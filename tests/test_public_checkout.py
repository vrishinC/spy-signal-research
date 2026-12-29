import json
import shutil
import tempfile
import unittest
from pathlib import Path

from scripts.spy_alerts import events
from src.live import FrozenModel
from src.optimize import predict_bundle
import pandas as pd


class CheckoutTests(unittest.TestCase):
    def test_daily_prior_without_training_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "models").mkdir()
            name = "spy_daily_prior.json"
            shutil.copy(Path(__file__).resolve().parents[1] / "models" / name, root / "models")
            service = FrozenModel(root / "runs/spy_optimization_001", project_root=root)
            model = service.bundle["probability_model"]
            self.assertAlmostEqual(predict_bundle(model, pd.DataFrame(index=[0]))[0], .5373754152823921)

    def test_alerts_report_only_published_eligible_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "forecasts").mkdir()
            (root / "forecasts/day.json").write_text(json.dumps(dict(
                status="research_only", prospective_eligible=True, target_date="2025-01-03",
                probability_up=.51, probability_down_or_flat=.49, model="prior")))
            orders = [dict(mode="SIMULATED", symbol="SPY", side=side, time=time,
                           price=price, shares=1, fee=.005)
                      for side, time, price in [("BUY", "2025-01-03T14:30:00Z", 100),
                                                ("SELL", "2025-01-03T21:00:00Z", 101)]]
            (root / "latest.json").write_text(json.dumps({"simulation":{"orders":orders}}))
            alerts = events(root)
            self.assertEqual(len(alerts), 3)
            self.assertIn("+0.99", alerts["SELL-2025-01-03T21:00:00Z"])
