import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import pandas as pd
from src.data_reconciliation import compare
from src.market_monitor import options
from src.providers.base_provider import Gateway, Unavailable, fresh, observation, stamp
from src.providers.nexus_provider import NexusProvider
from src.providers.provider_manager import ProviderManager
from src.providers.robinhood_provider import RobinhoodProvider
from src.research_forecast import evaluate, issue, publish
from src.simulated_portfolio import simulate

T = stamp("2025-01-07T21:00:00Z")


def daily(provider="robinhood", price=101):
    return observation(
        provider,
        "equity",
        "SPY",
        T,
        T,
        "split adjusted",
        "regular",
        dict(open=100.0, high=110.0, low=90.0, close=price, volume=1.0),
        precision="session",
    )


def forecast():
    return dict(
        target_date="2025-01-07",
        target_open_utc="2025-01-07T14:30:00Z",
        target_close_utc=T.isoformat(),
        issued_at_utc="2025-01-07T14:00:00Z",
        provider="robinhood",
        probability_up=0.7,
        model_sha256="test",
        prospective_eligible=True,
    )


class TestProviders(unittest.TestCase):
    def setUp(self):
        self.gateway = Mock()
        self.gateway.discover.return_value = (
            "oAuth",
            {
                "get_equity_quotes": dict(
                    type="object",
                    properties=dict(symbols=dict(type="array")),
                    required=["symbols"],
                )
            },
        )
        self.p = RobinhoodProvider(self.gateway)
        self.tool = "get_equity_quotes"
        self.args = dict(symbols=["SPY"])

    def test_denied(self):
        for tool in [
            "get_portfolio",
            "get_option_orders",
            "place_order",
            "cancel_orders",
            "transfer",
            "exercise_option",
            "review_equity_order",
        ]:
            with self.assertRaises(PermissionError):
                self.p.invoke(tool, {})
            with self.assertRaises(PermissionError):
                Gateway.call(Mock(), "robinhood", tool, {})
        self.gateway.call.assert_not_called()

    def test_no_auth(self):
        self.gateway.discover.return_value = ("notLoggedIn", {})
        with self.assertRaises(Unavailable):
            RobinhoodProvider(self.gateway).fetch("quote")
        self.gateway.call.assert_not_called()

    def test_permission_error(self):
        self.gateway.call.return_value = dict(
            isError=True, content=["401 unauthorized"]
        )
        with self.assertRaisesRegex(Unavailable, "permission denied"):
            self.p.fetch("quote")
        self.assertEqual(self.gateway.call.call_count, 1)

    @patch("src.providers.base_provider.time.sleep")
    def test_rate_limit_and_cache(self, sleep):
        self.gateway.call.side_effect = [
            dict(isError=True, content=["429"]),
            dict(content=[]),
        ]
        result = self.p.invoke(self.tool, self.args)
        self.assertEqual(result, self.p.invoke(self.tool, self.args))
        self.assertEqual(self.gateway.call.call_count, 2)
        sleep.assert_any_call(1)

    @patch("src.providers.base_provider.time.sleep")
    def test_timeout(self, _):
        self.gateway.call.side_effect = TimeoutError
        with self.assertRaises(Unavailable):
            self.p.fetch("quote")
        self.assertEqual(self.gateway.call.call_count, 3)

    def test_changed_schema(self):
        with self.assertRaises(Unavailable):
            self.p.invoke(self.tool, dict(symbols="SPY"))
        self.gateway.call.return_value = dict(
            structuredContent={"data": {"changed": []}}
        )
        m = ProviderManager(self.p)
        self.assertEqual(m.get("quote", "robinhood"), [])
        self.assertIn("error", m.audit[0])

    def test_fallback(self):
        a, b = Mock(), Mock()
        a.name = "a"
        b.name = "b"
        a.fetch.side_effect = Unavailable("missing")
        b.fetch.return_value = [daily()]
        m = ProviderManager(a, b)
        self.assertEqual(m.get("equity", "a"), [])
        b.fetch.assert_not_called()
        self.assertEqual(m.get("equity", "a", "b"), [daily()])
        self.assertTrue(m.audit[-1]["fallback"])

    def test_conflict_and_alignment(self):
        row = daily("nexustrade", 102)
        result = compare([daily(), row], T)
        self.assertEqual(result["issues"][0]["field"], "close")
        self.assertEqual(compare([daily(), dict(row, basis="raw")], T)["matched"], 0)
        self.assertEqual(
            compare(
                [
                    daily(),
                    dict(row, observed=(T - pd.Timedelta(seconds=1)).isoformat()),
                ],
                T,
            )["matched"],
            0,
        )

    def test_freshness(self):
        self.assertFalse(fresh(dict(daily(), ttl=10), T + pd.Timedelta(seconds=11)))
        self.assertFalse(fresh(daily(), T - pd.Timedelta(seconds=1)))
        with self.assertRaises(ValueError):
            stamp("2025-01-01")

    def test_modelled_book(self):
        x = dict(
            symbol="O:SPY250107C00100000",
            optionType="call",
            expirationDate="2025-01-07",
            strikePrice=100,
            quoteSource="fmv",
            hasTwoSidedBook=False,
            bid=1,
            ask=2,
        )
        row = NexusProvider(self.gateway).contract(
            x, dict(underlyingPrice=100, fetchedAt=T), T
        )
        self.assertNotIn("bid", row["values"])
        self.assertEqual(options([row], T)[0]["fresh_books"], 0)

    def test_option_skew(self):
        rows = []
        for strike, side, iv in [
            (99, "put", 0.22),
            (100, "call", 0.21),
            (101, "call", 0.18),
        ]:
            rows.append(
                observation(
                    "robinhood",
                    "chain",
                    "sample",
                    T,
                    T,
                    "quoted",
                    "regular",
                    dict(
                        expiration="2025-01-08",
                        spot=100,
                        spot_time=T,
                        strike=strike,
                        side=side,
                        iv=iv,
                        volume=10,
                        oi=5,
                        bid=1.0,
                        ask=1.2,
                    ),
                    120,
                )
            )
        self.assertAlmostEqual(options(rows, T)[0]["wing_put_minus_call_iv"], 0.04)
        self.assertEqual(
            options(rows, T + pd.Timedelta(minutes=3))[0]["fresh_books"], 0
        )


class TestResearch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_no_stale_issuance(self):
        self.assertEqual(
            issue([daily()], "test", {}, self.root)["status"], "unavailable_data"
        )
        self.assertFalse((self.root / "forecasts").exists())

    def test_immutable(self):
        path = self.root / "forecasts/2025-01-07.json"
        publish(path, forecast())
        self.assertEqual(
            publish(path, dict(forecast(), probability_up=0.1)), forecast()
        )
        self.assertEqual(evaluate([daily()], self.root)["accuracy"], 1)
        self.assertAlmostEqual(evaluate([daily(price=99)], self.root)["brier"], 0.09)
        self.assertEqual(json.loads(path.read_text()), forecast())

    def test_simulation(self):
        result = simulate([forecast()], [daily()], root=self.root)
        self.assertAlmostEqual(result["pnl"], 1 - 0.01 - 0.0201)
        self.assertEqual(result["orders"][0]["position"], 1)
        self.assertEqual(result["position"], 0)
        self.assertEqual(result["curve"][0]["benchmark"], 10001)

    def test_no_fill(self):
        self.assertFalse(
            simulate([forecast()], [daily("nexustrade")], root=self.root)["orders"]
        )
        self.assertFalse(
            simulate(
                [dict(forecast(), issued_at_utc=T.isoformat())],
                [daily()],
                root=self.root,
            )["orders"]
        )

    def test_complete_preopen_forecast_and_late_rejection(self):
        import pandas_market_calendars as mcal

        schedule = mcal.get_calendar("NYSE").schedule("2025-06-01", "2026-01-06")
        cutoff = stamp("2026-01-06T22:00:00Z")
        rows = [
            observation(
                "robinhood",
                "equity",
                "SPY",
                t,
                cutoff,
                "split adjusted",
                "regular",
                dict(
                    open=100.0, high=102.0, low=98.0, close=100 + i % 2, volume=1000.0
                ),
                precision="session",
            )
            for i, t in enumerate(schedule.market_close)
        ]
        with (
            patch("src.research_forecast.FrozenModel") as service,
            patch("src.research_forecast.now", return_value=cutoff) as clock,
        ):
            service.return_value.model_sha = "test"
            service.return_value.bundle = dict(
                specification=dict(
                    frozen_at_utc="2025-12-20T00:00:00Z",
                    training_label_end="2025-12-19",
                    selected_arm="prior",
                ),
                probability_model=dict(features=[], constant=0.55),
            )
            first = issue(rows, "test", {}, self.root)
            self.assertEqual(first.get("probability_up"), 0.55, first)
            self.assertEqual(first["target_date"], "2026-01-07")
            clock.return_value = stamp("2026-01-07T15:00:00Z")
            self.assertEqual(
                issue(rows, "late", {}, self.root)["status"], "unavailable_data"
            )


class TestBackgroundSettlement(unittest.TestCase):
    def test_independent_inputs(self):
        from src.market_monitor import pending_settlement

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for folder in ("forecasts", "outcomes", "simulation_inputs"):
                (root / folder).mkdir()
            name = "2026-12-28.json"
            (root / "forecasts" / name).touch()
            self.assertFalse(pending_settlement("2026-12-24", root))
            self.assertTrue(pending_settlement("2026-12-28", root))
            (root / "outcomes" / name).touch()
            self.assertTrue(pending_settlement("2026-12-28", root))
            (root / "simulation_inputs" / name).touch()
            self.assertFalse(pending_settlement("2026-12-28", root))
