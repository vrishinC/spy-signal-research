"""Offline component checks. Synthetic rows stay inside this test module."""

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from src import tv_chart

ASSETS = Path(tv_chart.__file__).with_name("tv_frontend")
START = 1_782_222_900


def payload():
    return {
        "id": "test",
        "symbol": "SPY",
        "timeframe": "5m",
        "candles": [
            dict(time=START + dt, open=2, high=4, low=1, close=3, volume=0)
            for dt in (0, 300, 900)
        ],
        "events": [
            dict(id=str(dt), kind=k, time=START + dt, name=k, detail="test")
            for dt, k in (
                (300, "bull"),
                (300.5, "buy"),
                (600, "sell"),
                (902, "abstain"),
            )
        ],
        "lines": [
            dict(
                pane="Probability",
                name="up",
                kind="line",
                color="#ffff00",
                data=[dict(time=START, value=0.5), dict(time=START + 300)],
            )
        ],
    }


class ChartContractTests(unittest.TestCase):
    def test_signals_and_fills_never_precede_availability(self):
        source = payload()
        prepared = tv_chart.prepare(source)
        self.assertEqual(
            [e["anchor"] - START for e in prepared["events"]], [300, 900, 900, 902]
        )
        for raw, placed in zip(source["events"], prepared["events"]):
            self.assertNotIn("anchor", raw)
            self.assertEqual(raw["time"], placed["time"])
            self.assertGreaterEqual(placed["anchor"], raw["time"])
        self.assertEqual(source["candles"], prepared["candles"])
        self.assertNotIn("value", prepared["lines"][0]["data"][1])

    def test_empty_chart_does_not_select_events(self):
        self.assertEqual(tv_chart.prepare(dict(payload(), candles=[]))["events"], [])

    def test_invalid_prices_and_times_rejected(self):
        for changes in (
            {"time": START * 1000},
            {"time": START + 300},
            {"time": START + 1.1},
            {"open": float("nan")},
            {"low": 3},
            {"volume": -1},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                view = payload()
                view["candles"][0].update(changes)
                tv_chart.prepare(view)
        view = payload()
        view["lines"][0]["data"][0]["value"] = float("inf")
        with self.assertRaises(ValueError):
            tv_chart.prepare(view)

    def test_stale_or_untrusted_selection_ignored(self):
        with patch("streamlit.components.v1.declare_component") as declare:
            declare.return_value.side_effect = ["300", "unknown", None]
            self.assertEqual(tv_chart.render(payload()), "300")
            self.assertIsNone(tv_chart.render(payload()))
            self.assertIsNone(tv_chart.render(payload()))

    def test_streamlit_component_render(self):
        app = AppTest.from_string(
            f"from src.tv_chart import render\nrender({payload()!r}, key='chart_test')"
        ).run()
        self.assertFalse(app.exception)
        component = app.get("component_instance")[0]
        args = json.loads(component.proto.json_args)
        self.assertEqual(args["payload"], tv_chart.prepare(payload()))
        self.assertEqual(args["key"], "chart_test")

    def test_pinned_standalone_and_attribution(self):
        bundle = ASSETS / "lightweight-charts.standalone.production.js"
        self.assertEqual(
            hashlib.sha256(bundle.read_bytes()).hexdigest(),
            "c46c8cf0ece6dbb2c827220ac3c4f530b839766b3f87ec604c6e4a4587f48cbd",
        )
        page = (ASSETS / "index.html").read_text()
        self.assertIn("https://www.tradingview.com/", page)
        self.assertIn("Copyright (с) 2025 TradingView, Inc.", page)
        self.assertIn(bundle.name, page)
        self.assertNotRegex(page, r"<script[^>]*\bsrc=.https?:")
        for file in ["NOTICE", "LICENSE", "fancy-canvas-LICENSE"]:
            self.assertTrue((ASSETS / file).is_file())

    @unittest.skipUnless(shutil.which("node"), "Node is optional for frontend tests")
    def test_incremental_updates_gaps_zoom_and_dst(self):
        script = """
            const assert = require("node:assert/strict");
            const {viewport, reconcile, style, timeLabels, labelLane, paneWeight} = require("./chart.js");
            const occupied = [[5, 160, 14], [25, 170, 32]];
            assert.equal(labelLane(occupied, 15, 180, 5, 100), 50);
            assert.equal(labelLane(occupied, 15, 180, 5, 50), undefined);
            assert.equal(labelLane(occupied, 180, 260, 5, 100), 14);
            assert.ok(paneWeight("Forward probability · abc") > paneWeight("Volume"));
            assert.ok(paneWeight("price") > paneWeight("Probability"));
            let calls = [];
            const series = {
                update: row => calls.push(["update", row]),
                setData: rows => calls.push(["replace", rows])
            };
            const a = {time:1, value:0.5}, b = {time:2}, c = {time:3, value:0.6};
            reconcile(series, [], [a]);
            reconcile(series, [a], [a,b,c]);
            reconcile(series, [a,b,c], [a,b,c]);
            reconcile(series, [a,b,c], [a,b]);
            assert.deepEqual(calls, [["replace",[a]], ["update",b], ["update",c], ["replace",[a,b]]]);

            // Replacing a historical value, including a high-only correction,
            // must not masquerade as an append or a no-op.
            calls = [];
            reconcile(series, [{time:1, high:3}, b], [{time:1, high:4}, b]);
            assert.equal(calls[0][0], "replace");
            const [, options] = style({kind:"area",pane:"Probability"});
            assert.equal(options.lineVisible,false);
            assert.equal(options.pointMarkersVisible,true);

            const old = [1,2,3,4,5], extended = [...old,6];
            const history = {from:1.2,to:3.2};
            assert.deepEqual(viewport(history,old,extended),history);
            assert.deepEqual(viewport(history,old,extended.slice(1)),{from:history.from-1,to:history.to-1});
            assert.deepEqual(viewport({from:2,to:5},old,extended),{from:3,to:6});
            const et = timeLabels("America/New_York");
            const winter = Date.parse("2026-01-05T14:35:00Z")/1000;
            const summer = Date.parse("2026-06-05T13:35:00Z")/1000;
            assert.equal(et.tick(winter,3),"09:35");
            assert.equal(et.tick(summer,3),"09:35");
            assert.equal(timeLabels("UTC").tick(summer,3),"13:35");
        """
        subprocess.run(["node", "-e", script], cwd=ASSETS, check=True, timeout=15)
