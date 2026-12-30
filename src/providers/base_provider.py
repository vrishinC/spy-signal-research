"""Only market data is dispatchable. OAuth stays in the Codex credential store."""

import json
import time
from pathlib import Path
from types import MappingProxyType

import jsonschema
import pandas as pd

from ..nexus_live import LiveDataError, MarketDataClient

URLS = MappingProxyType(
    dict(
        nexustrade="https://nexustrade.io/api/mcp",
        robinhood="https://agent.robinhood.com/mcp/trading",
    )
)
TOOLS = MappingProxyType(
    dict(
        nexustrade=("get_intraday_prices", "get_price_history", "get_options_chain"),
        robinhood=tuple(
            "get_equity_historicals get_equity_quotes get_equity_fundamentals get_equity_price_book get_equity_technical_indicators get_index_historicals get_index_quotes get_option_chains get_option_instruments get_option_quotes get_option_historicals".split()
        ),
    )
)


class Unavailable(Exception):
    pass


def now():
    return pd.Timestamp.now(tz="UTC")


def stamp(x):
    t = pd.Timestamp(x)
    if pd.isna(t) or t.tzinfo is None:
        raise ValueError("missing timezone")
    return t.tz_convert("UTC")


def observation(
    provider,
    kind,
    symbol,
    at,
    retrieved,
    basis,
    session,
    values,
    ttl=None,
    precision="instant",
    status="valid",
    published=None,
):
    t, r = stamp(at), stamp(retrieved)
    publication = stamp(published) if published is not None else None
    if not symbol or t > r or (publication is not None and not t <= publication <= r):
        raise ValueError("bad observation")
    return dict(
        provider=provider,
        kind=kind,
        symbol=symbol,
        observed=t.isoformat(),
        published=publication.isoformat() if publication is not None else None,
        ingested=r.isoformat(),
        available=r.isoformat(),
        availability_basis="first observed by collector",
        retrieved=r.isoformat(),
        basis=basis,
        session=session,
        precision=precision,
        freshness="historical"
        if ttl is None
        else ("fresh" if (r - t).total_seconds() <= ttl else "stale"),
        ttl=ttl,
        validation=status,
        values=values,
    )


def fresh(row, cutoff):
    t = stamp(cutoff)
    return (
        row["validation"] == "valid"
        and stamp(row["observed"])
        <= stamp(row.get("published") or row["observed"])
        <= stamp(row.get("ingested", row["retrieved"]))
        <= stamp(row["available"])
        <= stamp(row["retrieved"])
        <= t
        and (
            row["ttl"] is None
            or (t - stamp(row["observed"])).total_seconds() <= row["ttl"]
        )
    )


def server_config(name):
    return [
        "-c",
        f"mcp_servers.{name}.url=" + json.dumps(URLS[name]),
        "-c",
        f"mcp_servers.{name}.enabled_tools=" + json.dumps(TOOLS[name]),
    ]


class Gateway:
    def __init__(self):
        self.client = MarketDataClient(Path(__file__).resolve().parents[2], timeout=60)
        config = server_config("nexustrade") + server_config("robinhood")
        self.client._start(config)

    def discover(self, name):
        items = self.client._rpc(
            "mcpServerStatus/list", {"serverName": name, "detail": "toolsAndAuthOnly"}
        )["data"]
        for item in items:
            if item["name"] == name and item["httpUrl"] == URLS[name]:
                return item["authStatus"], {
                    k: v["inputSchema"]
                    for k, v in item["tools"].items()
                    if k in TOOLS[name] and v["name"] == k
                }
        raise Unavailable("endpoint not verified")

    def call(self, name, tool, args):
        if tool not in TOOLS[name]:
            raise PermissionError(tool)
        return self.client._rpc(
            "mcpServer/tool/call",
            dict(
                threadId=self.client.thread_id, server=name, tool=tool, arguments=args
            ),
        )


class BaseProvider:
    def __init__(self, gateway):
        self.gateway = gateway
        self.cache = {}
        self.last = 0
        self.health = {"verified_calls": [], "errors": [], "auth": "unknown"}
        self.schemas = {}
        try:
            auth, self.schemas = gateway.discover(self.name)
            self.health.update(auth=auth, coverage=list(self.schemas))
        except (Unavailable, LiveDataError, OSError, KeyError, TypeError):
            self.health["errors"].append("discovery failed")

    def invoke(self, tool, args):
        if tool not in TOOLS[self.name]:
            raise PermissionError(tool)
        if self.health["auth"] != "oAuth":
            raise Unavailable("OAuth required")
        if tool not in self.schemas:
            raise Unavailable("tool unavailable")
        schema = self.schemas[tool]
        if set(args) - set(schema.get("properties", {})):
            raise Unavailable("unrecognized arguments")
        try:
            jsonschema.validate(args, schema)
        except (jsonschema.ValidationError, jsonschema.SchemaError):
            raise Unavailable("input schema mismatch") from None
        key = json.dumps([tool, args], sort_keys=True)
        if key in self.cache and time.monotonic() - self.cache[key][0] < 15:
            return self.cache[key][1]
        for attempt in range(3):
            time.sleep(max(0, 0.4 - (time.monotonic() - self.last)))
            self.last = time.monotonic()
            try:
                raw = self.gateway.call(self.name, tool, args)
                if raw.get("isError") or "error" in raw:
                    err = str(raw).lower()
                    if any(
                        x in err for x in ["401", "403", "unauthorized", "forbidden"]
                    ):
                        raise Unavailable("permission denied")
                    if not any(
                        x in err for x in ["429", "rate limit", "503", "timeout"]
                    ):
                        raise Unavailable("provider error")
                else:
                    if not ("content" in raw or "structuredContent" in raw):
                        raise Unavailable("response schema changed")
                    result = raw, now()
                    self.cache[key] = time.monotonic(), result
                    if tool not in self.health["verified_calls"]:
                        self.health["verified_calls"].append(tool)
                    return result
            except (TimeoutError, ConnectionError):
                pass
            except (LiveDataError, OSError):
                raise Unavailable("MCP connection or authorization failed") from None
            if attempt < 2:
                time.sleep(2**attempt)
        raise Unavailable("rate limit or timeout")

    def fetch(self, kind, **params):
        raise NotImplementedError


if __name__ == "__main__":
    import argparse
    import subprocess

    parser = argparse.ArgumentParser(
        description="Sign in via Codex OAuth, with session-only tool restrictions"
    )
    parser.add_argument("provider", choices=URLS.keys())
    name = parser.parse_args().provider
    subprocess.run(["codex", *server_config(name), "mcp", "login", name], check=True)
