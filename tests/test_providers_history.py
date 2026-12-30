import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from src.data_reconciliation import compare
from src.providers.base_provider import Unavailable, fresh, observation, stamp
from src.providers.context import SYMBOLS, as_of, normalize, update
from src.providers.index_history import extract
from src.providers.provider_manager import ProviderManager
from src.providers.robinhood_provider import RobinhoodProvider, parse_book
from src.market_monitor import options

T = stamp("2025-01-03T22:00Z")


def book(**kwargs):
    row = dict(
        symbol="SPY",
        updated_at=T.isoformat(),
        bids=[{"price": 99}, {"price": 100}],
        asks=[{"price": 102}, {"price": 101}],
    )
    row.update(kwargs)
    return parse_book({"structuredContent": {"data": {"books": [row]}}}, "SPY", T)


def fixture(price):
    bar = dict(
        begins_at="2025-01-03T00:00Z",
        session="reg",
        open_price=100,
        close_price=price,
        high_price=105,
        low_price=98,
        volume=100,
    )
    return dict(
        provider="robinhood",
        retrieved=T.isoformat(),
        args=dict(
            symbols=["SPY"],
            start_time="2025-01-03",
            end_time="2025-01-03",
            adjustment_type="split",
            interval="day",
            bounds="regular",
        ),
        results=[dict(symbol="SPY", bounds="regular", interval="day", bars=[bar])],
    )


class HistoryTests(unittest.TestCase):
    def test_revision_cutoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.json").write_text(json.dumps(fixture(100)))
            (root / "b.json").write_text(
                json.dumps(dict(fixture(101), retrieved="2025-01-04T01:00Z"))
            )
            self.assertFalse(as_of(root, "2025-01-03T21:59Z")[0])
            self.assertEqual(as_of(root, T)[0]["SPY"].close.iloc[0], 100)
            frames, versions = as_of(root, "2025-01-04T02:00Z")
            self.assertEqual(frames["SPY"].close.iloc[0], 101)
            self.assertEqual(versions[-1]["revised"]["SPY"], ["2025-01-03"])

    def test_bad_sessions(self):
        d = fixture(100)
        d["args"]["start_time"] = "2025-01-02"
        with self.assertRaises(ValueError):
            normalize(d)
        d = fixture(100)
        d["results"][0]["bars"] *= 2
        with self.assertRaises(ValueError):
            normalize(d)

    def test_index_interpolation(self):
        d = fixture(100)
        d["args"]["instrument_ids"] = ["sample"]
        d["results"] = [
            dict(
                symbol="VIX",
                interval="day",
                instrument_id="sample",
                bars=[
                    dict(begins_at="2025-01-03T00:00Z", close_value=10),
                    dict(
                        begins_at="2025-01-04T00:00Z", interpolated=True, close_value=11
                    ),
                ],
            )
        ]
        self.assertEqual(extract(d).tolist(), [10])

    def test_book_diagnostics(self):
        r = book()
        self.assertEqual(r["values"], {"bid": 100, "ask": 101})
        self.assertEqual(compare([r], T)["issues"][0]["fields"], ["session"])
        self.assertFalse(fresh(book(asks=[{"price": 90}]), T))
        for field, value, error in [
            ("bids", [], "missing bids"),
            ("asks", [{"price": "nan"}], "invalid book"),
            ("updated_at", "2025-01-03T22:01Z", "after receipt"),
            ("updated_at", "bad", "schema"),
        ]:
            with self.assertRaisesRegex(Unavailable, error):
                book(**{field: value})

    def test_duplicate(self):
        provider = Mock()
        provider.name = "robinhood"
        provider.fetch.return_value = [book(), book()]
        manager = ProviderManager(provider)
        self.assertFalse(manager.get("book", "robinhood"))
        self.assertEqual(manager.audit[0]["error"], "duplicate observation")

    def test_publication(self):
        with self.assertRaises(ValueError):
            observation(
                "robinhood",
                "quote",
                "SPY",
                T,
                T,
                "raw",
                "regular",
                {},
                published="2025-01-03T22:01Z",
            )
        self.assertIsNone(book()["published"])
        self.assertFalse(fresh(dict(book(), ingested="2025-01-03T22:01Z"), T))

    def test_cached_update_and_overlap(self):
        provider = Mock()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = fixture(101)
            first["args"]["symbols"] = SYMBOLS
            first["results"] = [dict(first["results"][0], symbol=s) for s in SYMBOLS]
            (root / "20250103.json").write_text(json.dumps(first))
            update(root, provider, "2025-01-03", "2025-01-03")
            provider.data.assert_not_called()
            provider.name = "robinhood"
            provider.data.return_value = first["results"], stamp("2025-01-06T22:00Z")
            update(root, provider, "2025-01-01", "2025-01-06")
            self.assertEqual(provider.data.call_args.kwargs["start_time"], "2025-01-03")
            self.assertEqual(len(list(root.glob("*.json"))), 2)

    def test_early_close_bar(self):
        provider = RobinhoodProvider.__new__(RobinhoodProvider)
        bar = fixture(100)["results"][0]["bars"][0]
        result = dict(symbol="SPY", interval="5minute", bounds="regular", bars=[bar])
        provider.data = Mock(return_value=([result], stamp("2025-11-28T19:00Z")))

        def read():
            return provider.fetch(
                "equity", start="2025-11-28", end="2025-11-28", interval="5minute"
            )

        bar["begins_at"] = "2025-11-28T17:55Z"
        self.assertEqual(len(read()), 1)
        bar["begins_at"] = "2025-11-28T18:00Z"
        with self.assertRaisesRegex(Unavailable, "exchange grid"):
            read()

    def test_nonstandard_contract_is_quarantined(self):
        provider = Mock()
        provider.name = "nexustrade"
        provider.fetch.return_value = [
            observation(
                "nexustrade",
                "chain",
                "B1SPY250103C00100000",
                T,
                T,
                "quoted",
                "regular",
                dict(side="call", strike=100, expiration="2025-01-03", spot=100),
            )
        ]
        rows = ProviderManager(provider).get("chain", "nexustrade")
        self.assertEqual(rows[0]["validation"], "contract identity mismatch")
        self.assertEqual(options(rows, T), [])
