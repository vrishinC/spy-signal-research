import unittest
import numpy as np
from src.backtest import simulate,statistics
from src.correlation_analysis import bh_adjust

class BacktestTests(unittest.TestCase):
    def test_round_trip_costs_and_cash(self):
        bt=simulate([.7,.3,.5],[.01,-.02,.5],cost_bps=2,slippage_bps=1)
        np.testing.assert_allclose(bt.net_return,[.0094,.0194,0])
        self.assertEqual(statistics(bt)['trade_count'],2)

    def test_long_cash_never_shorts(self):
        bt=simulate([.3,.8],[-.1,.1],long_short=False)
        self.assertEqual(bt.position.iloc[0],0)

    def test_first_loss_in_drawdown(self):
        bt=simulate([.8],[-.1],cost_bps=0,slippage_bps=0)
        self.assertAlmostEqual(statistics(bt)['max_drawdown'],-.1)

    def test_invalid_inputs(self):
        for p,r in [([1.2],[0]),([.5],[np.nan]),([.4,.6],[0])]:
            with self.assertRaises(ValueError): simulate(p,r)

    def test_bh_known_values(self):
        np.testing.assert_allclose(bh_adjust([.01,.04,.03]),[.03,.04,.04])
