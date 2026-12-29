import unittest
import numpy as np
from fetch_alpha import normalize
from direction_model import paired_log_loss_interval

HEADER = 'date,expiration,strike,type,bid,ask,volume,implied_volatility,delta\n'

class IngestionTests(unittest.TestCase):
    def test_vendor_mapping(self):
        rows = normalize(HEADER+'2024-01-02,2024-02-02,470,call,8,9,100,0.22,0.54\n', '2024-01-02')
        self.assertEqual(rows[0]['iv'], '0.22')
        self.assertNotIn('implied_volatility', rows[0])

    def test_wrong_date_rejected(self):
        with self.assertRaisesRegex(ValueError, 'quote date'):
            normalize(HEADER+'2024-01-03,2024-02-02,470,call,8,9,100,0.22,0.54\n', '2024-01-02')

    def test_api_error_and_empty_chain_rejected(self):
        for raw in ['{"Information":"rate limit"}', HEADER]:
            with self.assertRaises(ValueError):
                normalize(raw, '2024-01-02')

class EvaluationTests(unittest.TestCase):
    def test_identical_predictions_have_zero_paired_uncertainty(self):
        result = paired_log_loss_interval([0, 1]*30, [.4, .6]*30, [.4, .6]*30)
        self.assertEqual(result['mean'], 0)
        self.assertEqual(result['ci95'], [0, 0])

    def test_better_predictions_have_negative_loss_difference(self):
        result = paired_log_loss_interval([0, 1]*30, [.5]*60, [.1, .9]*30)
        self.assertLess(result['ci95'][1], 0)
        self.assertAlmostEqual(result['mean'], -np.log(.9)+np.log(.5))
