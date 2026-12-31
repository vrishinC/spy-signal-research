"""Optional local technical-event inbox. No public listener, brokerage or execution path."""

import argparse
from collections import deque
from contextlib import closing
from datetime import datetime, timezone
from functools import lru_cache
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import logging
import math
import os
from pathlib import Path
import re
import sqlite3
import time

import pandas_market_calendars as mcal

LOG = logging.getLogger("tv.inbox")
EVENTS = frozenset(
    {
        "breakout",
        "ma_crossover",
        "pattern_confirmation",
        "rsi_threshold",
        "volume_anomaly",
        "volatility_event",
    }
)
FIELDS = {
    "event_id",
    "symbol",
    "timeframe",
    "bar_timestamp",
    "alert_timestamp",
    "event_type",
    "reference_price",
    "indicator_version",
}
LIMIT = 2048
DEFAULT_DB = Path("data/market_research/tradingview/events.sqlite")
ROUTE = "/research/tradingview"


def _utc(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,3})?Z",
        value,
    ):
        raise ValueError("UTC timestamp required")
    return datetime.fromisoformat(value)


def _object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON field")
    return obj


@lru_cache(maxsize=4)
def _session(day):
    calendar = mcal.get_calendar("NYSE").schedule(day, day)
    if calendar.empty:
        raise ValueError("no session")
    return calendar.iloc[0]


def validate(body, received):
    """Validate a confirmed close against a server-supplied aware UTC receipt clock."""
    if len(body) > LIMIT:
        raise ValueError("oversized")
    data = json.loads(body.decode("utf-8"), object_pairs_hook=_object)
    if not isinstance(data, dict) or data.keys() != FIELDS:
        raise ValueError("unexpected keys")
    if (
        data["symbol"] != "SPY"
        or data["timeframe"] != "5"
        or data["indicator_version"] != "1.0.0"
        or not isinstance(data["event_type"], str)
        or data["event_type"] not in EVENTS
    ):
        raise ValueError("unsupported signal")
    price = data["reference_price"]
    if (
        type(price) not in (int, float)
        or not 0 < price < 1_000_000
        or not math.isfinite(price)
    ):
        raise ValueError("invalid price")
    bar, alert = _utc(data["bar_timestamp"]), _utc(data["alert_timestamp"])
    if not (bar <= alert <= received and (received - bar).total_seconds() <= 120):
        raise ValueError("expired or premature")
    session = _session(bar.date())
    if (
        bar.second
        or bar.microsecond
        or bar.minute % 5
        or not session.market_open < bar <= session.market_close
    ):
        raise ValueError("invalid bar")
    if data["event_id"] != f"SPY-5-{int(bar.timestamp()) * 1000}-{data['event_type']}":
        raise ValueError("inconsistent event ID")
    return data


class Inbox:
    """Single-owner loopback server. The SQLite insert is the acknowledgement boundary."""

    def __init__(self, path, token, limit=30):
        if not isinstance(token, str) or not re.fullmatch(
            "[A-Za-z0-9_-]{43,128}", token
        ):
            raise ValueError("Supply a random token via OPTIONSSIGNAL_WEBHOOK_TOKEN")
        self.auth = ("Bearer " + token).encode()
        self.recent = deque()
        self.limit = limit
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS events (event_id TEXT PRIMARY KEY, received_utc TEXT NOT NULL, payload TEXT NOT NULL)"
            )

    def connect(self):
        return sqlite3.connect(self.path, timeout=0.25, autocommit=True)

    def allow(self, auth):
        now = time.monotonic()
        while self.recent and now - self.recent[0] >= 60:
            self.recent.popleft()
        if len(self.recent) >= self.limit:
            return 429
        self.recent.append(now)
        if not compare_digest(self.auth, auth.encode("utf-8")):
            return 401
        return 200

    def save(self, body, received):
        try:
            event = validate(body, received)
        except (ValueError, TypeError, OverflowError, RecursionError):
            return 422
        payload = json.dumps(
            event, sort_keys=True, separators=(",", ":"), allow_nan=False
        )
        key = event["event_id"]
        try:
            with closing(self.connect()) as db:
                cursor = db.execute(
                    "INSERT OR IGNORE INTO events VALUES (?,?,?)",
                    (key, received.isoformat(), payload),
                )
                if cursor.rowcount:
                    return 202
                previous = db.execute(
                    "SELECT payload FROM events WHERE event_id=?", (key,)
                ).fetchone()
                return 200 if previous and previous[0] == payload else 409
        except sqlite3.Error:
            return 503


class Handler(BaseHTTPRequestHandler):
    """Require authenticated local relay traffic. Never echo or log incoming content."""

    timeout = 1

    def log_message(self, *args):
        pass

    def send_error(self, code, *args, **kwargs):
        self.reply(code)

    def reply(self, status):
        LOG.info("webhook status=%d", status)
        self.send_response_only(status)
        self.send_header("Content-Length", "0")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

    def do_POST(self):
        inbox = self.server.inbox
        headers = self.headers
        auth = headers.get_all("Authorization", [])
        result = inbox.allow(auth[0] if len(auth) == 1 else "")
        if result != 200:
            return self.reply(result)
        if self.path != ROUTE:
            return self.reply(404)
        if (
            len(headers.get_all("Content-Type", [])) != 1
            or headers.get_content_type() != "application/json"
        ):
            return self.reply(415)
        lengths = headers.get_all("Content-Length", [])
        if (
            "Transfer-Encoding" in headers
            or "Content-Encoding" in headers
            or len(lengths) != 1
            or not re.fullmatch(r"[1-9][0-9]{0,8}", lengths[0])
        ):
            return self.reply(400)
        length = int(lengths[0])
        if length > LIMIT:
            return self.reply(413)
        body = self.rfile.read(length)
        if len(body) != length:
            return self.reply(400)
        self.reply(inbox.save(body, datetime.now(timezone.utc)))


class LocalServer(HTTPServer):
    def __init__(self, inbox, port=8765):
        self.inbox = inbox
        super().__init__(("127.0.0.1", port), Handler)

    def handle_error(self, request, client_address):
        LOG.warning("local delivery failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    os.umask(0o077)
    logging.basicConfig(level=logging.INFO)
    try:
        inbox = Inbox(DEFAULT_DB, os.environ.pop("OPTIONSSIGNAL_WEBHOOK_TOKEN", ""))
    except ValueError as exc:
        parser.error(str(exc))
    with LocalServer(inbox, args.port) as server:
        LOG.info(
            "local research inbox listening on 127.0.0.1 port %d", server.server_port
        )
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
