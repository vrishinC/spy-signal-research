"""Offline formula and source checks. No TradingView compiler or live alerts."""

from datetime import datetime
from pathlib import Path
import re
from statistics import stdev
import unittest

import numpy as np
import pandas as pd

from src.chart_patterns import patterns
from src.technical_indicators import indicators
from src.tv_webhook import EVENTS, validate

BASE = Path(__file__).resolve().parents[1] / "tradingview"
OVERLAY, PANE, STRATEGY = (
    (BASE / f"OptionsSignal_{name}.pine").read_text()
    for name in ("Indicator", "Pane", "Strategy")
)


def block(text, name):
    return text.split("// Shared " + name, 1)[1].split("// End shared " + name, 1)[0]


def reference(bars):
    """Scalar calculation matching the Pine defaults, independent of pandas ewm/rolling."""
    out, closes, highs, lows, volumes, turnover, changes = [], [], [], [], [], [], []
    means = {}

    def smooth(key, x, alpha):
        means[key] = alpha * x + (1 - alpha) * means.get(key, x)
        return means[key]

    for i, (_, o, h, low, c, v) in enumerate(bars.itertuples()):
        row = {}
        if i:
            delta = c - closes[-1]
            changes.append(c / closes[-1] - 1)
            gain = smooth("gain", max(delta, 0), 1 / 14)
            loss = smooth("loss", max(-delta, 0), 1 / 14)
            if i >= 14:
                row["rsi_14"] = 100 * gain / (gain + loss) if gain + loss else 50
        tr = max(h - low, abs(h - closes[-1]), abs(low - closes[-1])) if i else h - low
        atr = smooth("atr", tr, 1 / 14)
        if i >= 13:
            row["atr_14_pct"] = atr / c
        ema = smooth("ema50", c, 2 / 51)
        if i >= 49:
            row["ema_gap_50"] = c / ema - 1
        macd = smooth("quick", c, 2 / 13) - smooth("slow", c, 2 / 27)
        if i >= 25:
            row["macd"] = macd / c
            signal = smooth("signal", macd, 2 / 10)
            if i >= 33:
                row["macd_hist"] = (macd - signal) / c

        if i >= 40:
            top, bottom = max(highs[-40:]), min(lows[-40:])
            recent = closes[-9:] + [c]
            pole = closes[-10] / closes[-20] - 1
            slope = sum((j - 4.5) * x for j, x in enumerate(recent)) / 82.5 / c
            narrow = max(recent) / min(recent) - 1 < abs(pole)
            row.update(
                range_breakout=float(c > top),
                range_breakdown=float(c < bottom),
                failed_breakout=float(h > top and c < top),
                failed_breakdown=float(low < bottom and c > bottom),
                bull_flag=float(pole > 0.04 and -0.003 < slope < 0 and narrow),
                bear_flag=float(pole < -0.04 and 0 < slope < 0.003 and narrow),
                doji=float(h > low and abs(c - o) <= 0.1 * (h - low)),
                inside_bar=float(h < highs[-1] and low > lows[-1]),
                outside_bar=float(h > highs[-1] and low < lows[-1]),
            )
        closes.append(c)
        highs.append(h)
        lows.append(low)
        volumes.append(v)
        turnover.append(v * (h + low + c) / 3)
        if i >= 19:
            total = sum(volumes[-20:])
            row["vwap_20"] = sum(turnover[-20:]) / total if total else np.nan
            row["relative_volume_20"] = v * 20 / total if total else np.nan
            mean = sum(closes[-20:]) / 20
            row["bollinger_width"] = 4 * stdev(closes[-20:]) / mean
            row["sma_gap_20"] = c / mean - 1
        if i >= 20:
            row["realized_volatility_20"] = stdev(changes[-20:])
        out.append(row)
    return pd.DataFrame(out, index=bars.index)


def fixture():
    i = np.arange(170)
    c = 105 + 8 * np.sin(i / 7) + 0.015 * i
    c[55], c[80] = 125, 84
    return pd.DataFrame(
        dict(
            open=c - 0.4 * np.cos(i),
            high=c + 1,
            low=c - 1.1,
            close=c,
            volume=1000 + i % 9,
        ),
        index=pd.bdate_range("2024-01-01", periods=len(i)),
    )


class PineFormulas(unittest.TestCase):
    def test_scalar_formulas_and_missing_warmup_match_project(self):
        bars = fixture()
        expected = indicators(bars).join(patterns(bars))
        actual = reference(bars)
        for key in actual:
            np.testing.assert_allclose(
                actual[key],
                expected[key],
                rtol=0,
                atol=1e-10,
                equal_nan=True,
                err_msg=key,
            )
        self.assertGreater(actual.range_breakout.sum(), 0)
        self.assertGreater(actual.range_breakdown.sum(), 0)

    def test_flat_prices_and_zero_volume(self):
        bars = fixture()
        bars.loc[:, ["high", "low", "open", "close"]] = 100.0
        bars["volume"] = 0
        actual = reference(bars)
        self.assertTrue(actual.rsi_14.iloc[14:].eq(50).all())
        self.assertTrue(actual.vwap_20.isna().all())
        self.assertTrue(actual.relative_volume_20.isna().all())
        self.assertTrue(actual.atr_14_pct.iloc[13:].eq(0).all())

    def test_replacing_future_keeps_closed_prefix(self):
        bars = fixture()
        prior = reference(bars.iloc[:91])
        bars.iloc[91:, :4] *= 1.45
        bars.iloc[91:, 4] *= 10
        pd.testing.assert_frame_equal(prior, reference(bars).iloc[:91])


class PineSources(unittest.TestCase):
    def test_shared_logic_agrees_in_standalone_scripts(self):
        for text in (OVERLAY, PANE, STRATEGY):
            self.assertTrue(text.startswith("//@version=6\n"))
            self.assertIn("bool confirmed = barstate.isconfirmed", text)
            self.assertIn("syminfo.session != session.regular", text)
            self.assertEqual(
                block(text, "calculations"), block(OVERLAY, "calculations")
            )
            self.assertNotRegex(
                text, r"(?i)probability_up|forecast_id|logistic_|sigmoid"
            )
            self.assertNotRegex(text, r"offset\s*=\s*-|\[\s*-\d|\bvarip\b")
        self.assertEqual(
            block(OVERLAY, "technical state"), block(STRATEGY, "technical state")
        )
        self.assertEqual(
            block(OVERLAY, "range and volume"), block(PANE, "range and volume")
        )

    def test_confirmed_history_and_data_boundaries(self):
        self.assertEqual((OVERLAY + PANE + STRATEGY).count("request."), 1)
        self.assertIn(
            'request.security(syminfo.tickerid, "1D", [high[1], low[1], close[1]], lookahead = barmerge.lookahead_on)',
            OVERLAY,
        )
        for snippet in (
            "bool ready = confirmed",
            "bool mature = confirmed and bar_index >= window",
            "ta.highest(high[1], window)",
            "ta.lowest(low[1], window)",
            "ta.stdev(close, basisLength, false)",
            "time == nextOpen",
            "nextOpen == rangeEnd",
            "label.new(bar_index, high,",
            "bool pivot = barstate.isconfirmed",
            "price[k] > leftMax and price[k] >= rightMax",
            "ta.linreg(close, 10, 0) - ta.linreg(close, 10, 1)",
            "float pole = close[10] / close[20] - 1",
        ):
            self.assertIn(snippet, OVERLAY)
        for script in (OVERLAY, PANE, STRATEGY):
            # Conservative budget for these scripts. Dynamic colors can use extra counts.
            calls = re.findall(
                r"\b(?:plot|plotshape|barcolor|fill|alertcondition)\(", script
            )
            self.assertLessEqual(len(calls) + 8, 64)
        self.assertNotIn(
            "timenow", OVERLAY.split("utc(int stamp)")[0] + PANE + STRATEGY
        )

    def test_simulation_settings(self):
        for setting in (
            "initial_capital = 10000",
            "commission_value = 0.005",
            "slippage = 8",
            "process_orders_on_close = false",
            "calc_on_every_tick = false",
            "calc_on_order_fills = false",
            "pyramiding = 0",
            "qty = 1",
            "time_close < sessionEnd - 10 * 60000",
            "strategy.position_size == 0",
        ):
            self.assertIn(setting, STRATEGY)
        self.assertEqual(STRATEGY.count("disable_alert = true"), 2)
        self.assertNotRegex(
            STRATEGY, r"strategy\.short|\balert\(|immediately\s*=\s*true"
        )
        self.assertNotRegex(OVERLAY + PANE, r"strategy\.")

    def test_pine_json_template_against_local_inbox(self):
        self.assertIn("if sendJSON and confirmed and barstate.isrealtime", OVERLAY)
        self.assertIn('timeframe.period == "5" and session.ismarket', OVERLAY)
        self.assertIn('input.bool(false, "Enable research JSON', OVERLAY)
        self.assertIn(
            'string eventId = "SPY-5-" + str.tostring(time_close) + "-" + kind', OVERLAY
        )
        kinds = re.findall(r'emitResearch\("(\w+)"\)', OVERLAY)
        self.assertCountEqual(kinds, EVENTS)
        self.assertEqual(OVERLAY.count("alertcondition("), 12)
        # Interpolate only these fixed symbols into the actual Pine string literals.
        expression = OVERLAY.split("string payload = ")[1].splitlines()[0]
        for kind in kinds:
            values = {
                "eventId": f"SPY-5-1735914900000-{kind}",
                "utc(time_close)": "2025-01-03T14:35:00Z",
                "utc(timenow)": "2025-01-03T14:35:01Z",
                "kind": kind,
                "str.tostring(close, format.mintick)": "590.25",
            }
            body = "".join(
                part[1:-1] if part.startswith("'") else values[part]
                for part in expression.split(" + ")
            )
            data = validate(
                body.encode(), datetime.fromisoformat("2025-01-03T14:35:02Z")
            )
            self.assertEqual(data["event_type"], kind)


if __name__ == "__main__":
    unittest.main()
