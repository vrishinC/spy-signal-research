"""Synthetic tests of receipt boundaries and historical-only market panels."""

import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd
from streamlit.testing.v1 import AppTest

from src.tv_chart import prepare
from src.tv_markets import (
    chain_frame,
    expiration_stats,
    lead_lag,
    options_payload,
    panel,
    price_basis_verified,
    ratio,
)


class MarketsTests(unittest.TestCase):
    def setUp(self):
        self.t = pd.Timestamp("2025-01-02T21:00:30Z")
        self.when = self.t.isoformat()
        self.rows = [
            dict(
                provider="robinhood",
                kind="chain",
                symbol=f"SPY250117{s[0].upper()}00100000",
                validation="valid",
                observed=self.when,
                available=self.when,
                retrieved=self.when,
                values=dict(
                    expiration="2025-01-17",
                    strike=100.0,
                    spot=100.0,
                    spot_time=self.when,
                    side=s,
                    oi=20,
                    volume=n,
                    iv=0.20,
                    delta=delta,
                    gamma=0.005,
                    bid=1.0,
                    ask=1.05,
                ),
            )
            for s, n, delta in [("put", 12, -0.4), ("call", 4, 0.6)]
        ]
        self.frame = pd.DataFrame(
            [
                dict(
                    open=99.0,
                    high=101.0,
                    low=98.0,
                    close=100.0,
                    volume=130,
                    available=self.t,
                )
            ],
            index=pd.DatetimeIndex(["2025-01-02T21:00:00Z"]),
        )
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "data/market_research"
        self.root.mkdir(parents=True)

    def test_chain_normalization_availability_and_timing(self):
        data = chain_frame(self.rows, "robinhood", self.t)
        self.assertAlmostEqual(ratio(data, "volume"), 3.0)
        self.assertAlmostEqual(data.delta_shares.sum(), 400.0)
        self.assertTrue(
            chain_frame(self.rows, "robinhood", self.t - pd.Timedelta("1s")).empty
        )
        self.assertTrue(chain_frame(self.rows, "nexustrade", self.t).empty)
        self.assertTrue(chain_frame(self.rows * 2, "robinhood", self.t).empty)
        self.rows[0]["values"]["strike"] = 110.0
        self.rows[1]["values"]["ask"] = 0.99
        self.assertTrue(chain_frame(self.rows, "robinhood", self.t).empty)

    def test_move_and_reference_lines_cannot_predate_receipt(self):
        data = chain_frame(self.rows, "robinhood", self.t)
        move = expiration_stats(data, self.t).iloc[0]["move"]
        self.assertAlmostEqual(move, 20 * np.sqrt((15 - 30 / 86400) / 365))
        payload = prepare(options_payload(self.frame, data, self.t, move))
        self.assertEqual(len(payload["candles"]), 1)
        self.assertEqual(len(payload["lines"]), 4)
        self.assertTrue(
            all(
                x["time"] >= self.t.timestamp()
                for line in payload["lines"]
                for x in line["data"]
            )
        )
        stale = self.t + pd.Timedelta("3min")
        old = chain_frame(self.rows, "robinhood", stale)
        self.assertTrue(np.isnan(expiration_stats(old, stale).iloc[0]["move"]))

    def test_price_basis_mismatch_or_future_reference_blocks_overlay(self):
        row = dict(
            kind="equity",
            symbol="SPY",
            precision="session",
            session="regular",
            validation="valid",
            observed=self.frame.index[0].isoformat(),
            available=self.when,
            retrieved=self.when,
            values=dict(unadjusted_close=100.0),
        )
        self.assertTrue(price_basis_verified(self.frame, [row], self.t))
        self.assertFalse(
            price_basis_verified(self.frame, [row], self.t - pd.Timedelta("1s"))
        )
        row["values"]["unadjusted_close"] = 101.0
        self.assertFalse(price_basis_verified(self.frame, [row], self.t))

    def test_vintage_mode_and_missing_observations(self):
        data = self.root.parent / "research_context/a"
        data.mkdir(parents=True)
        (data / "manifest.json").write_text(
            json.dumps(dict(versions=[dict(available=self.when)]))
        )
        (data / "SPY.csv").write_text(
            "date,close\n2024-12-27,100\n2024-12-31,99\n2025-01-02,101\n"
        )
        cutoff = self.t - pd.Timedelta("1min")
        self.assertTrue(panel(self.root, cutoff)[0].empty)
        prices, returns, _ = panel(self.root, cutoff, True)
        self.assertEqual(prices.index[-1], pd.Timestamp("2024-12-31"))
        self.assertTrue(returns.SPY.isna().all())

    def test_lag_direction_and_dropped_unpaired_days(self):
        series = pd.Series(np.random.default_rng(0).normal(size=105))
        changes = pd.DataFrame({"SPY": series.shift(1), "x": series})
        lead = lead_lag(changes, "x", 1)
        self.assertAlmostEqual(lead["correlation"], 1)
        self.assertEqual(lead["pairs"], 104)
        self.assertLess(abs(lead_lag(changes, "x", -1)["correlation"]), 0.3)

    def test_saved_snapshot_view(self):
        (self.root / "latest.json").write_text(
            json.dumps(dict(rows=self.rows, retrieved=self.when))
        )
        app = AppTest.from_string(
            f'from pathlib import Path;from src.tv_markets import render_options;render_options(Path("{self.root}"))',
            default_timeout=15,
        ).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.metric[0].value, "3.00")
        self.assertEqual(app.metric[2].value, "20.00%")
