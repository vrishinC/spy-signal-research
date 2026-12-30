"""Local SPY quote replay. No network, broker client, order export or live execution."""

import json
import math
import re
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path
from statistics import mean, stdev

import pandas as pd
import pandas_market_calendars as mcal

STRATEGIES = ("prior", "technical", "options", "combined", "buy_hold", "cash")
INITIAL = 10_000.0


@dataclass(frozen=True)
class Limits:
    shares: int = 1
    exposure: float = 0.25
    loss: float = 250.0
    drawdown: float = 0.05
    fee: float = 0.005
    slippage_bps: float = 1.0
    delay_seconds: int = 1
    ttl_seconds: int = 120
    max_spread_bps: float = 30

    def __post_init__(self):
        if not all(
            type(x) in (int, float) and math.isfinite(x) and x >= 0
            for x in asdict(self).values()
        ):
            raise ValueError("Invalid limit")
        if not (
            type(self.shares) is int
            and self.shares >= 1
            and 0 < self.exposure <= 1
            and 0 < self.drawdown <= 1
            and self.loss > 0
            and self.slippage_bps < 10000
        ):
            raise ValueError("Invalid size, risk limit or costs")


def stamp(value):
    t = pd.Timestamp(value)
    if pd.isna(t) or t.tzinfo is None:
        raise ValueError("Use aware timestamps")
    return t.tz_convert("UTC")


@lru_cache(maxsize=32)
def session(day):
    schedule = mcal.get_calendar("NYSE").schedule(day, day)
    if schedule.empty:
        raise ValueError("Exchange closed")
    return schedule.iloc[0].market_open, schedule.iloc[0].market_close


def check_quote(at, available, bid, ask, size, ttl):
    t = stamp(at)
    received = stamp(available) if available is not None else t
    if not (
        all(math.isfinite(x) for x in (bid, ask))
        and 0 < bid <= ask
        and type(size) is int
        and size > 0
    ):
        raise ValueError("Invalid quote or depth")
    opened, closed = session(t.date())
    if not opened <= t <= received <= closed or (received - t).total_seconds() > ttl:
        raise ValueError("Stale, future or off-session quote")
    return t, received, closed


def option_fill(
    symbol, contract, quote, *, submitted, buy, quantity=1, fee=0.65, slip=0.02
):
    """Quote-only approximation for an identified standard long SPY contract."""
    match = re.fullmatch(r"SPY(\d{6})([CP])(\d{8})", symbol)
    if not match or contract["symbol"] != symbol or quote["symbol"] != symbol:
        raise ValueError("Contract identity mismatch")
    expiry = pd.Timestamp(contract["expiration"]).date()
    if (
        expiry.strftime("%y%m%d") != match[1]
        or contract["right"] != match[2]
        or contract["strike"] != int(match[3]) / 1000
        or contract["strike"] <= 0
        or contract["multiplier"] != 100
        or contract["standard"] is not True
        or contract["tradable"] is not True
    ):
        raise ValueError("Invalid or nonstandard contract")
    bid, ask = quote["bid"], quote["ask"]
    depth = quote["ask_size" if buy else "bid_size"]
    t, _, closed = check_quote(quote["at"], quote["available"], bid, ask, depth, 120)
    if not (
        type(buy) is bool
        and type(quantity) is int
        and 0 < quantity <= depth
        and stamp(contract["available"]) <= stamp(submitted) < t < closed
        and stamp(submitted).date() == t.date() <= expiry
        and (ask - bid) / ((ask + bid) / 2) <= 0.25
        and all(math.isfinite(x) and x >= 0 for x in (fee, slip))
    ):
        raise ValueError("Expired, illiquid or unavailable contract")
    price = ask + slip if buy else bid - slip
    if price <= 0:
        raise ValueError("Impossible fill")
    return dict(
        mode="SIMULATED",
        symbol=symbol,
        at=t.isoformat(),
        quantity=quantity,
        price=price,
        fee=fee * quantity,
        cash_change=quantity * ((-1 if buy else 1) * price * 100 - fee),
    )


def blank():
    return dict(
        cash=INITIAL,
        equity=INITIAL,
        peak=INITIAL,
        position=0,
        basis=0.0,
        realized=0.0,
        unrealized=0.0,
        costs=0.0,
        turnover=0.0,
        drawdown=0.0,
        max_drawdown=0.0,
        halted=False,
        pending=None,
        exposure=0.0,
        signals=0,
        outstanding_exit=False,
    )


def risk(s, bid, limits):
    s["unrealized"] = s["position"] * bid - s["basis"]
    s["equity"] = s["cash"] + s["position"] * bid
    s["peak"] = max(s["peak"], s["equity"])
    s["drawdown"] = s["equity"] / s["peak"] - 1
    s["max_drawdown"] = min(s["drawdown"], s["max_drawdown"])
    s["exposure"] = s["position"] * bid / s["equity"] if s["equity"] else 0.0
    if s["drawdown"] <= -limits.drawdown or INITIAL - s["equity"] >= limits.loss:
        s["halted"] = True
    if (
        not math.isclose(
            s["equity"], INITIAL + s["realized"] + s["unrealized"], abs_tol=1e-6
        )
        or s["cash"] < 0
    ):
        raise ArithmeticError("Portfolio out of balance")


def transition(strategy, s, q, limits, events, previous=None):
    t, r, closed = stamp(q["at"]), stamp(q["available"]), stamp(q["close"])
    bid, ask = q["bid"], q["ask"]
    mid = (bid + ask) / 2

    def event(status, **fields):
        events.append(dict(strategy=strategy, status=status, **fields))

    def cancel(reason):
        if s["pending"]:
            event("cancelled", reason=reason, **s["pending"])
            s["pending"] = None

    if (
        previous
        and previous["at"][:10] != q["at"][:10]
        and strategy != "buy_hold"
        and s["position"]
    ):
        s["outstanding_exit"] = True
        event("missed_exit", reason="overnight exposure after incomplete close")
    risk(s, bid, limits)
    forced = s["halted"] or s["exposure"] > limits.exposure or s["outstanding_exit"]
    flat = strategy != "buy_hold" and closed - r <= pd.Timedelta(minutes=10)
    if q["halt"]:
        s["halted"] = forced = True
    order = s["pending"]
    if order:
        submitted = stamp(order["submitted"])
        buy = order["side"] == "BUY"
        if submitted.date() != t.date() or (buy and (flat or forced)):
            cancel("expired or blocked by risk")
        elif (
            t > submitted
            and (t - submitted).total_seconds() >= limits.delay_seconds
            and t < closed
        ):
            n = order["shares"]
            price = (ask if buy else bid) * (
                1 + (1 if buy else -1) * limits.slippage_bps / 10000
            )
            fee = limits.fee * n
            amount = n * price
            if (
                n > q["size"]
                or (ask - bid) / mid * 10000 > limits.max_spread_bps
                or (
                    buy
                    and (
                        amount + fee > s["cash"]
                        or amount + fee > s["equity"] * limits.exposure
                    )
                )
                or (not buy and amount - fee + s["cash"] < 0)
            ):
                event("rejected", reason="depth, spread, cash or exposure", **order)
            else:
                net = None
                if buy:
                    s["basis"] = amount + fee
                    s["cash"] -= s["basis"]
                    s["position"] = n
                else:
                    net = amount - fee - s["basis"]
                    s["realized"] += net
                    s["cash"] += amount - fee
                    s["position"] = 0
                    s["basis"] = 0.0
                    s["outstanding_exit"] = False
                cost = fee + n * abs(price - mid)
                s["costs"] += cost
                s["turnover"] += amount
                event(
                    "filled",
                    price=price,
                    fee=fee,
                    cost=cost,
                    cash=s["cash"],
                    pnl=net,
                    **order,
                )
            s["pending"] = None
    risk(s, bid, limits)
    signal = q["signals"].get(strategy)
    if signal is not None:
        s["signals"] += 1
    if strategy == "buy_hold":
        signal = True
    if forced or flat or s["halted"] or s["exposure"] > limits.exposure:
        signal = False
    if flat and s["position"]:
        s["outstanding_exit"] = True
    if r >= closed:
        cancel("market close")
        return
    if signal is None:
        return
    if s["pending"] and (s["pending"]["side"] == "BUY") != signal:
        cancel("superseded")
    if not s["pending"] and signal != bool(s["position"]):
        s["pending"] = dict(
            side="BUY" if signal else "SELL",
            submitted=r.isoformat(),
            shares=limits.shares if signal else s["position"],
        )
        event("queued", **s["pending"])


def metrics(s, profits, days, exposure):
    wins = [v for v in profits if v > 0]
    losses = [v for v in profits if v < 0]
    values = [INITIAL, *days.values()]
    returns = [b / a - 1 for a, b in zip(values, values[1:]) if a > 0]
    annual = vol = sharpe = sortino = None
    if len(returns) >= 252:
        annual = (s["equity"] / INITIAL) ** (252 / len(returns)) - 1
        vol = stdev(returns) * math.sqrt(252)
        downside = math.sqrt(252 * mean(min(v, 0) ** 2 for v in returns))
        sharpe = 252 * mean(returns) / vol if vol else None
        sortino = 252 * mean(returns) / downside if downside else None
    return dict(
        total_return=s["equity"] / INITIAL - 1,
        annual_return=annual,
        volatility=vol,
        sharpe=sharpe,
        sortino=sortino,
        trades=len(profits),
        win_rate=len(wins) / len(profits) if profits else None,
        average_win=mean(wins) if wins else None,
        average_loss=mean(losses) if losses else None,
        expected_value=mean(profits) if profits else None,
        profit_factor=-sum(wins) / sum(losses) if losses else None,
        turnover_ratio=s["turnover"] / INITIAL,
        market_exposure=mean(exposure) if exposure else None,
    )


class PaperBook:
    """A SQLite transaction commits all six portfolios or none. Each tick is immutable."""

    def __init__(self, path, limits=None, *, readonly=False):
        self.path = Path(path)
        self.readonly = readonly
        if readonly:
            with closing(
                sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
            ) as db:
                self.limits = Limits(
                    **json.loads(
                        db.execute("SELECT value FROM settings WHERE id=1").fetchone()[
                            0
                        ]
                    )
                )
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS ticks (at TEXT PRIMARY KEY, quote TEXT, states TEXT, events TEXT)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY, value TEXT)"
            )
            db.execute(
                "INSERT OR IGNORE INTO settings VALUES(1,?)",
                (json.dumps(asdict(limits or Limits())),),
            )
            self.limits = Limits(
                **json.loads(
                    db.execute("SELECT value FROM settings WHERE id=1").fetchone()[0]
                )
            )
            if limits and limits != self.limits:
                raise ValueError("Use a separate ledger for changed limits")

    def step(
        self,
        at,
        bid,
        ask,
        signals,
        *,
        available=None,
        size=1,
        source="quote",
        halt=False,
    ):
        if self.readonly:
            raise PermissionError("Read-only ledger")
        t, r, closed = check_quote(
            at, available, bid, ask, size, self.limits.ttl_seconds
        )
        if source not in ("quote", "candle_proxy") or not isinstance(halt, bool):
            raise ValueError("Unknown source or halt flag")
        if any(
            k not in STRATEGIES[:4] or type(v) is not bool for k, v in signals.items()
        ):
            raise ValueError("Expected explicit boolean long targets")
        key = t.isoformat()
        q = dict(
            at=key,
            available=r.isoformat(),
            close=closed.isoformat(),
            bid=float(bid),
            ask=float(ask),
            size=size,
            source=source,
            signals=dict(signals),
            halt=halt,
        )
        raw = json.dumps(q, sort_keys=True, allow_nan=False)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            duplicate = db.execute(
                "SELECT quote,states FROM ticks WHERE at=?", (key,)
            ).fetchone()
            if duplicate:
                if duplicate[0] != raw:
                    raise ValueError("Conflicting inputs for saved timestamp")
                return json.loads(duplicate[1])
            last = db.execute(
                "SELECT quote,states FROM ticks ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
            if last:
                prev = json.loads(last[0])
                if (
                    t <= stamp(prev["at"])
                    or r < stamp(prev["available"])
                    or source != prev["source"]
                ):
                    raise ValueError("Out-of-order or inconsistent source")
            states = json.loads(last[1]) if last else {s: blank() for s in STRATEGIES}
            events = []
            for strategy, s in states.items():
                transition(strategy, s, q, self.limits, events, prev if last else None)
            db.execute(
                "INSERT INTO ticks VALUES(?,?,?,?)",
                (
                    key,
                    raw,
                    json.dumps(states, allow_nan=False),
                    json.dumps(events, allow_nan=False),
                ),
            )
        return states

    def _rows(self):
        with closing(
            sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            for row in db.execute(
                "SELECT quote,states,events FROM ticks ORDER BY rowid"
            ):
                yield tuple(map(json.loads, row))

    def journal(self):
        return [
            dict(mode="SIMULATED", at=q["at"], source=q["source"], **event)
            for q, _, events in self._rows()
            for event in events
        ]

    def reconcile(self):
        expected = {s: blank() for s in STRATEGIES}
        previous = None
        for q, states, events in self._rows():
            generated = []
            for name, s in expected.items():
                transition(name, s, q, self.limits, generated, previous)
            previous = q
            if expected != states or generated != events:
                raise ArithmeticError("Ledger replay disagrees with balances or fills")
        return True

    def summary(self):
        results = {s: blank() for s in STRATEGIES}
        days, profits, exposure = (
            {s: factory() for s in STRATEGIES} for factory in (dict, list, list)
        )
        for q, results, events in self._rows():
            for name, s in results.items():
                days[name][q["at"][:10]] = s["equity"]
                exposure[name].append(s["exposure"])
            for event in events:
                if event.get("pnl") is not None:
                    profits[event["strategy"]].append(event["pnl"])
        for name, s in results.items():
            s.update(metrics(s, profits[name], days[name], exposure[name]))
        return results

    def curve(self):
        return [
            dict(at=q["at"], strategy=name, equity=s["equity"], drawdown=s["drawdown"])
            for q, states, _ in self._rows()
            for name, s in states.items()
        ]
