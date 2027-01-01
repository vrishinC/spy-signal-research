"""Deterministic adversarial fixtures. No live observations or external requests."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from src import forward_models as fm


def candles(begin="2026-12-10", end="2026-12-17"):
    sched = fm.calendar(begin, end)
    idx = pd.DatetimeIndex(
        [
            t
            for row in sched.itertuples()
            for t in pd.date_range(
                row.market_open, row.market_close, freq="5min", inclusive="right"
            )
        ]
    )
    x = np.arange(len(idx))
    price = 100 + np.sin(x / 5)
    return pd.DataFrame({"open": 100.0, "close": price, "available": idx}, index=idx)


def studies(frame):
    return pd.DataFrame(
        {
            "ret_1": frame.close.pct_change(fill_method=None).fillna(0),
            "trend_sign": 1.0,
            "volatility_ratio": 0.5,
            "volatility_change": 0.9,
        }
    )


class ForwardTests(unittest.TestCase):
    def test_half_day_and_holiday(self):
        sched = fm.calendar("2026-12-24", "2026-12-28")
        penultimate = pd.Timestamp("2026-12-24T17:55Z")
        self.assertIsNone(fm.boundaries(penultimate, sched, "15m"))
        self.assertEqual(
            fm.boundaries(penultimate, sched, "next"),
            (pd.Timestamp("2026-12-28T14:30Z"), pd.Timestamp("2026-12-28T21:00Z")),
        )
        self.assertEqual(
            fm.boundaries(penultimate, sched, "remaining"),
            (pd.Timestamp("2026-12-24T18:00Z"),) * 2,
        )
        self.assertIsNone(fm.boundaries(penultimate + fm.STEP, sched, "5m"))

    def test_exact_target_and_forward_references(self):
        f = candles()
        sched = fm.check(f, studies(f))
        for horizon in fm.HORIZONS:
            rows = fm.targets(f, sched, horizon)
            self.assertTrue((rows.bar_end < rows.entry_utc).all())
            self.assertTrue((rows.entry_utc <= rows.target_end_utc).all())
            if horizon == "next":
                self.assertTrue((rows.entry_price == 100.0).all())
                self.assertTrue(
                    (rows.target_end_utc.dt.date > rows.bar_end.dt.date).all()
                )
            else:
                self.assertTrue(
                    (rows.target_end_utc.dt.date == rows.bar_end.dt.date).all()
                )
                np.testing.assert_allclose(
                    rows.realized_return, rows.exit_price / rows.price - 1
                )
                if horizon != "remaining":
                    self.assertTrue(
                        (
                            (rows.target_end_utc - rows.bar_end)
                            == pd.Timedelta(horizon)
                        ).all()
                    )

    def test_complete_grid_and_holdout(self):
        for f in (candles().iloc[1:], candles().drop(candles().index[20])):
            with self.assertRaises(ValueError):
                fm.check(f, studies(f))
        f = candles("2026-12-31", "2026-12-31")
        with self.assertRaisesRegex(ValueError, "reserved"):
            fm.train(f, studies(f), {}, pd.DataFrame())

    def test_earlier_fold_independent_of_validation_labels(self):
        f = candles()

        def fit(frame):
            return fm.train(
                frame,
                studies(frame),
                dict(core=["ret_1"]),
                pd.DataFrame({"trend": "Up", "volatility": "Low"}, index=f.index),
            )[1]

        first = fit(f)
        self.assertTrue(
            (
                pd.to_datetime(first.training_cutoff_utc, utc=True)
                < pd.to_datetime(first.session, utc=True)
            ).all()
        )
        f.iloc[-1, 1] *= 2
        second = fit(f)
        self.assertFalse(
            first.outcome.equals(second.outcome)
            and first.realized_return.equals(second.realized_return)
        )
        pd.testing.assert_series_equal(first.probability_up, second.probability_up)
        pd.testing.assert_series_equal(first.expected_return, second.expected_return)

    def test_prediction_cutoff_late_receipts_and_corrupt_artifact(self):
        f = candles()
        model = fm.fit(
            fm.targets(f, fm.check(f, studies(f)), "15m").join(
                studies(f), on="bar_end"
            ),
            ["ret_1"],
            "15m",
        )
        artifact = {"models": {"15m": model}, "frozen_at_utc": "2026-12-31T23:00:00Z"}
        live = candles("2027-01-04", "2027-01-04").iloc[:12]
        t = live.index[-1]
        with (
            tempfile.TemporaryDirectory() as root,
            patch(
                "src.providers.base_provider.now",
                return_value=t + pd.Timedelta(seconds=20),
            ) as clock,
        ):
            file = Path(root) / "models.json"
            file.write_text(json.dumps(artifact))
            (row,) = fm.predict(live, studies(live), root)
            self.assertAlmostEqual(
                row["probability_up"],
                fm.expit(
                    row["intercept"] + sum(row["contributions_log_odds"].values())
                ),
            )
            self.assertEqual(row["status"], fm.STATUS)
            clock.return_value = t + fm.STEP
            self.assertEqual(fm.predict(live, studies(live), root), [])
            clock.return_value = t
            late = live.copy()
            late.loc[t, "available"] = t + fm.STEP
            self.assertEqual(fm.predict(late, studies(live), root), [])
            model["intercept"] += 1
            file.write_text(json.dumps(artifact))
            with self.assertRaises(ValueError):
                fm.predict(live, studies(live), root)

    def test_confidence_intervals_require_two_blocks(self):
        self.assertEqual(fm.interval([1] * 9, 5), (None, None))
        self.assertEqual(fm.interval([1] * 10, 5), (1.0, 1.0))
