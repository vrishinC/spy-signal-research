"""Offline HTTP exchange over a socket pair. No external listeners."""

import json
from contextlib import closing
from datetime import datetime
from pathlib import Path
import secrets
import socket
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from src.tv_webhook import EVENTS, Handler, Inbox, ROUTE


def message(bar="2025-11-28T18:00:00Z", kind="breakout", **changes):
    data = dict(
        event_id=f"SPY-5-{int(datetime.fromisoformat(bar).timestamp()) * 1000}-{kind}",
        symbol="SPY",
        timeframe="5",
        bar_timestamp=bar,
        alert_timestamp=bar,
        event_type=kind,
        reference_price=100.01,
        indicator_version="1.0.0",
    )
    return json.dumps(dict(data, **changes)).encode()


class TestWebhook(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.token = secrets.token_urlsafe(32)
        self.path = Path(tmp.name) / "inbox.sqlite"
        self.inbox = Inbox(self.path, self.token)
        self.t = datetime.fromisoformat("2025-11-28T18:00:11Z")

    def request(self, body, auth, media="application/json"):
        a, b = socket.socketpair()
        with a, b, patch("src.tv_webhook.datetime", wraps=datetime) as clock:
            clock.now.return_value = self.t
            headers = [
                f"POST {ROUTE} HTTP/1.1",
                "Host: localhost",
                f"Content-Length: {len(body)}",
                f"Content-Type: {media}",
                f"Authorization: Bearer {auth}",
                "",
                "",
            ]
            a.sendall("\r\n".join(headers).encode() + body)
            Handler(b, ("127.0.0.1", 1), SimpleNamespace(inbox=self.inbox))
            response = a.recv(1024)
            return int(response.split()[1])

    def test_local_http_and_persistent_dedup(self):
        with self.assertLogs("tv.inbox", level="INFO") as logs:
            self.assertEqual(self.request(message(), self.token), 202)
            self.inbox = Inbox(self.path, self.token)
            self.assertEqual(self.request(message(), self.token), 200)
            self.assertEqual(
                self.request(message(reference_price=102), self.token), 409
            )
        self.assertNotIn(self.token, str(logs.output))
        self.assertNotIn("reference_price", str(logs.output))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0], 1)

    def test_relay_auth_and_limits(self):
        with self.assertRaises(ValueError):
            Inbox(self.path, "")
        self.inbox = Inbox(self.path, self.token, limit=3)
        self.assertEqual(self.request(message(), "invalid"), 401)
        self.assertEqual(self.request(message(), self.token, "text/plain"), 415)
        self.assertEqual(self.request(b"x" * 2049, self.token), 413)
        self.assertEqual(self.request(message(), self.token), 429)

    def test_bar_and_clock(self):
        for ts in [
            "2025-11-28T18:05:00Z",
            "2025-11-27T16:00:00Z",
            "2025-11-28T17:59:00Z",
            "2025-11-28T14:30:00Z",
        ]:
            self.assertEqual(
                self.inbox.save(message(ts), datetime.fromisoformat(ts)), 422
            )
        self.assertEqual(
            self.inbox.save(message(), datetime.fromisoformat("2025-11-28T18:02:01Z")),
            422,
        )
        for alert in [
            "2025-11-28T17:59:59Z",
            "2025-11-28T18:00:30Z",
            "2025-11-28T18:00:00",
        ]:
            self.assertEqual(
                self.inbox.save(message(alert_timestamp=alert), self.t), 422
            )

    def test_strict_shape(self):
        for body in [
            b"[]",
            b"{}",
            b"bad",
            message()[:-1] + b',"symbol":"SPY"}',
            message(event_id="x"),
            message(symbol="QQQ"),
            message(timeframe=5),
            message(kind="trade"),
            message(indicator_version="2"),
            message(order=True),
            *[message(reference_price=x) for x in (False, 0, -1, float("nan"), "102")],
        ]:
            self.assertEqual(self.inbox.save(body, self.t), 422)
        for kind in EVENTS:
            self.assertEqual(self.inbox.save(message(kind=kind), self.t), 202)
