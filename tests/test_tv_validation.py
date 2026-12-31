"""Independent completed-bar, calculation and point-in-time contract checks.

All prices here are deterministic adversarial test fixtures.
"""

import unittest

import numpy as np
import pandas as pd

from src import tv_analysis as studies, tv_chart, tv_data
from src.technical_indicators import indicators


def session(start, count=78):
    end = pd.date_range(start, periods=count, freq="5min", tz="UTC", name="end")
    i = np.arange(count)
    c = 100 + np.sin(i / 3) + i / 25
    return pd.DataFrame(
        dict(
            open=c + 0.1,
            high=c + 0.5,
            low=c - 0.3,
            close=c,
            volume=10 + i,
            available=end + pd.Timedelta(seconds=7),
        ),
        index=end,
    )


def feed(f):
    rows = []
    for end, b in f.iterrows():
        rows.append(
            dict(
                kind="equity",
                provider="robinhood",
                symbol="SPY",
                precision="5minute start",
                session="regular",
                basis="split adjusted",
                validation="valid",
                observed=(end - pd.Timedelta("5min")).isoformat(),
                available=b.available.isoformat(),
                retrieved=b.available.isoformat(),
                values=b[tv_data.OHLCV].to_dict(),
            )
        )
    return rows


class IndependentCharts(unittest.TestCase):
    def test_asof_mixed_receipts_revisions_and_missing_candles(self):
        f = session("2026-12-28 14:35", 6)
        rows = feed(f)
        late = f.index[-1] + pd.Timedelta("2min")
        rows[1].update(available=late.isoformat(), retrieved=late.isoformat())
        revision = dict(
            rows[0],
            available=late.isoformat(),
            retrieved=late.isoformat(),
            values=dict(rows[0]["values"], volume=500),
        )
        early = tv_data.normalize([revision, *rows], as_of=late - pd.Timedelta("1s"))
        self.assertEqual(list(tv_data.aggregate(early, "15m").index), [f.index[-1]])
        full = tv_data.aggregate(
            tv_data.normalize([revision, *rows], as_of=late), "15m"
        )
        self.assertEqual(full.available.iloc[0], late)
        self.assertEqual(full.volume.iloc[0], 33)
        self.assertEqual(full.high.iloc[0], f.high.iloc[:3].max())
        self.assertEqual(full.low.iloc[0], f.low.iloc[:3].min())
        self.assertEqual(full.open.iloc[0], f.open.iloc[0])
        self.assertEqual(full.close.iloc[0], f.close.iloc[2])
        with self.assertRaises(ValueError):
            tv_data.normalize(
                [*rows, dict(rows[0], values=revision["values"])], as_of=late
            )

    def test_dst_regular_session_open_and_early_close(self):
        a = session("2026-03-06 14:35")
        b = session("2026-03-09 13:35")
        c = session("2026-12-24 14:35", 42)
        bars = tv_data.normalize(feed(pd.concat([a, b, c])), as_of="2026-12-25T00:00Z")
        four = tv_data.aggregate(bars, "4h")
        self.assertEqual(
            list(four.index),
            [a.index[47], a.index[-1], b.index[47], b.index[-1], c.index[-1]],
        )
        self.assertEqual(four.volume.iloc[-1], c.volume.sum())
        self.assertTrue(tv_data.aggregate(c.iloc[:-1], "4h").empty)
        values = studies.studies(bars, "5m")
        self.assertTrue(values["Opening high"].loc[b.index[:5]].isna().all())
        self.assertEqual(values["Opening high"][b.index[5]], b.high.iloc[:6].max())
        self.assertEqual(values["Previous low"][b.index[0]], a.low.min())
        typical = (b.close + b.high + b.low) / 3
        self.assertAlmostEqual(values["VWAP"][b.index[0]], typical.iloc[0])
        self.assertAlmostEqual(
            values["VWAP"][b.index[-1]], np.average(typical, weights=b.volume)
        )
        gapped = studies.studies(b.drop(b.index[1]), "5m")
        self.assertTrue(gapped["VWAP"].iloc[1:].isna().all())
        self.assertTrue(gapped["Opening high"].isna().all())

    def test_scalar_and_training_parity(self):
        f = pd.concat([session(f"2026-12-{d} 14:35") for d in [28, 29, 30]])
        out = studies.studies(f, "5m")
        trained = indicators(f)
        for name, col, scale in [
            ("RSI", "rsi_14", 1),
            ("ATR", "atr_14_pct", f.close),
            ("ADX", "adx_14", 1),
            ("Relative volume", "relative_volume_20", 1),
            ("Realized volatility", "realized_volatility_20", 100),
            ("MACD histogram", "macd_hist", f.close),
        ]:
            np.testing.assert_allclose(out[name], trained[col] * scale, equal_nan=True)
        np.testing.assert_allclose(
            out["MACD"][0], trained.macd * f.close, equal_nan=True
        )
        for n in (10, 20, 50, 100, 200):
            self.assertAlmostEqual(out[f"SMA {n}"].iloc[-1], sum(f.close[-n:]) / n)
        for n in (9, 21, 50, 200):
            avg = f.close.iloc[0]
            for close in f.close.iloc[1:]:
                avg += (close - avg) * 2 / (n + 1)
            self.assertAlmostEqual(out[f"EMA {n}"].iloc[-1], avg)
        self.assertAlmostEqual(
            out["Bollinger Bands"][0].iloc[-1],
            np.mean(f.close[-20:]) + 2 * np.std(f.close[-20:], ddof=1),
        )
        self.assertAlmostEqual(
            out["Trend line"].iloc[-1],
            np.polyval(np.polyfit(range(40), f.close[-40:], 1), 39),
        )
        self.assertAlmostEqual(
            out["OBV"].iloc[-1], np.sign(np.diff(f.close)) @ f.volume.to_numpy()[1:]
        )

    def test_future_price_and_volume_invariance_all_patterns_and_lines(self):
        f = pd.concat([session("2026-12-28 14:35"), session("2026-12-29 14:35")])
        prefix = f.iloc[:87]
        later = f.copy()
        later.loc[f.index[87] :, tv_data.OHLCV] *= 5
        before = studies.detect(prefix)
        after = studies.detect(later)
        pd.testing.assert_frame_equal(before, after.loc[prefix.index])
        options = dict(
            overlays=studies.OVERLAYS,
            panels=studies.PANELS,
            pattern_names=studies.PATTERNS,
        )
        first = tv_chart.prepare(studies.build_payload(prefix, **options))
        second = tv_chart.prepare(studies.build_payload(later, **options))
        cutoff = int(prefix.index[-1].timestamp())
        self.assertTrue(first["events"])
        self.assertTrue(first["zones"])
        for name, key in [("candles", "time"), ("events", "time"), ("zones", "end")]:
            self.assertEqual(
                first[name], [item for item in second[name] if item[key] <= cutoff]
            )
        for old, new in zip(first["lines"], second["lines"], strict=True):
            self.assertEqual(old["data"], new["data"][: len(prefix)])
            self.assertEqual(
                [x["time"] for x in old["data"]], [x["time"] for x in first["candles"]]
            )
        for e in first["events"]:
            self.assertEqual(e["anchor"], e["time"])
            name = e["id"].split(":")[1]
            t = pd.Timestamp(e["time"], unit="s", tz="UTC")
            self.assertEqual(
                studies.describe_pattern(later, after, name, t),
                studies.describe_pattern(prefix, before, name, t),
            )

    def test_pattern_receipt_and_unknown_volume(self):
        f = session("2026-12-28 14:35")
        f["volume"] = 0
        f.loc[f.index[-1], ["close", "high"]] = [120.0, 121.0]
        late = f.index[-1] + pd.Timedelta("2h")
        f.loc[f.index[-2], "available"] = late
        detection = studies.detect(f)
        self.assertEqual(detection.range_breakout.iloc[-1], 1)
        details = studies.describe_pattern(f, detection, "range_breakout", f.index[-1])
        self.assertEqual(pd.Timestamp(details["Source available"]), late)
        self.assertIsNot(details["Volume ≥ 1.2×"], True)

    def test_intraday_logits_and_fill_times_on_coarse_chart(self):
        from src import tv_replay as replay

        f = session("2026-12-28 14:35")
        clock = f.index[53]
        data = replay.reconstructed(f, "2026-12-28", clock)
        model = replay.load_model()
        expected = []
        for i, c in enumerate(f.close.iloc[:54]):
            log_ratio = np.log(c / f.close.iloc[0])
            z = model["intercept"] + model["coefficient"] * 100 * log_ratio / np.sqrt(
                (385 - 5 * i) / 390
            )
            expected.append(1 / (1 + np.exp(-np.clip(z, -35, 35))))
        np.testing.assert_allclose(
            [r["probability_up"] for r in data[1]], expected, atol=1e-12, rtol=0
        )
        self.assertTrue(
            all(r["outcome"] is None and not r["eligible"] for r in data[1])
        )
        payload, summary, complete = replay.view(data, "2026-12-28", "30m", [], "audit")
        self.assertTrue(complete)
        rendered = tv_chart.prepare(payload)
        self.assertEqual(len(rendered["candles"]), 9)
        self.assertEqual(
            len(
                next(
                    line["data"] for line in rendered["lines"] if line["name"] == "Up %"
                )
            ),
            54,
        )
        fills = [e for e in rendered["events"] if e["kind"] in ("buy", "sell")]
        self.assertTrue(fills)
        self.assertTrue(
            all(
                e["time"] <= e["anchor"] <= clock.timestamp()
                for e in rendered["events"]
            )
        )
        self.assertAlmostEqual(
            summary["equity"],
            summary["cash"] + summary["position"] * (f.close.loc[clock] - 0.005),
        )

    def test_default_atr_envelope_and_warmup(self):
        f = session("2026-12-28 14:35")
        high, low = studies.studies(f, "5m")["ATR bands"]
        self.assertTrue(high.iloc[:19].isna().all())
        atr = f.high.iloc[0] - f.low.iloc[0]
        for i in range(1, len(f)):
            previous = f.close.iloc[i - 1]
            tr = max(f.high.iloc[i], previous) - min(f.low.iloc[i], previous)
            atr += (tr - atr) / 14
        center = f.close.iloc[-20:].mean()
        self.assertAlmostEqual(high.iloc[-1], center + 2 * atr)
        self.assertAlmostEqual(low.iloc[-1], center - 2 * atr)
