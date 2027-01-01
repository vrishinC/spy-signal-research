"""Independent one-lot option research alternatives. No brokerage or ledger writes."""

from dataclasses import dataclass, field
import json
from functools import lru_cache
from math import isfinite, log, sqrt
from pathlib import Path
import pandas as pd
from scipy.special import ndtr
from .providers.base_provider import stamp
from .tv_data import calendar, ET

CC = "SELL_COVERED_CALL"
CSP = "SELL_CASH_SECURED_PUT"
SHARES = "STRATEGY INELIGIBLE — INSUFFICIENT SHARES"
CASH = "STRATEGY INELIGIBLE — INSUFFICIENT COLLATERAL"
FEE = 0.65
SLIP = 0.01
# side, signed opening legs ordered low strike to high strike, thesis
PLANS = {
    "BUY_CALL": ("call", (1,), 1),
    "BUY_PUT": ("put", (1,), -1),
    CC: ("call", (-1,), -1),
    CSP: ("put", (-1,), 1),
    "BULL_CALL_SPREAD": ("call", (1, -1), 1),
    "BEAR_PUT_SPREAD": ("put", (-1, 1), -1),
    "BULL_PUT_CREDIT_SPREAD": ("put", (1, -1), 1),
    "BEAR_CALL_CREDIT_SPREAD": ("call", (-1, 1), -1),
}
ERRORS = (KeyError, ValueError, TypeError, OverflowError, ArithmeticError, OSError)


def _number(value):
    if isinstance(value, bool) or not isfinite(float(value)):
        raise ValueError("Missing numeric evidence")
    return float(value)


@lru_cache(maxsize=8)
def _snapshot(path, mtime):
    return json.loads(path.read_text())


def _history(root, t):
    # Filenames on this installation encode receipt time. Never use the mutable latest snapshot for replay.
    folder = Path(root) / "snapshots"
    if not folder.is_dir():
        return []
    for path in sorted(folder.glob("*.json"), reverse=True):
        if path.stem > t.strftime("%Y%m%dT%H%M%S%fZ"):
            continue
        raw = _snapshot(path, path.stat().st_mtime_ns)
        if stamp(raw["retrieved"]) <= t:
            return raw["rows"]
    return []


def _close(expiry):
    day = str(pd.Timestamp(expiry).date())
    schedule = calendar(day, day)
    if schedule.empty:
        raise ValueError("No exchange session")
    return schedule.iloc[0].market_close


def _books(rows, t, end, price):
    found: dict[str, dict | None] = {}
    for r in rows:
        try:
            if (
                r["kind"] != "chain"
                or r["validation"] != "valid"
                or r["provider"] != "robinhood"
            ):
                continue
            v = r["values"]
            # This adapter supports only verified standard SPY physicals.
            if (
                v.get("adjusted") is not False
                or v.get("multiplier") != 100
                or v.get("deliverable") != {"symbol": "SPY", "shares": 100, "cash": 0}
                or v.get("spot_basis") != "raw"
                or v.get("partial") is not False
            ):
                continue
            at = stamp(r["observed"])
            pub = stamp(r.get("published") or at)
            spot_time = stamp(v["spot_time"])
            ttl = min(120, _number(r.get("ttl", 120)))
            if not (
                at
                <= pub
                <= stamp(r["ingested"])
                <= stamp(r["available"])
                <= stamp(r["retrieved"])
                <= t
                and 0 < ttl
                and (t - at).total_seconds() <= ttl
                and 0 <= (t - spot_time).total_seconds() <= ttl
            ):
                continue
            expiry = pd.Timestamp(v["expiration"]).date()
            side = v["side"]
            q = {
                k: _number(v[k])
                for k in (
                    "strike",
                    "bid",
                    "ask",
                    "spot",
                    "iv",
                    "delta",
                    "gamma",
                    "theta",
                    "vega",
                    "oi",
                    "volume",
                    "bid_size",
                    "ask_size",
                )
            }
            k = q["strike"]
            if (
                side not in ("call", "put")
                or k <= 0
                or abs(k * 1000 - round(k * 1000)) > 1e-6
            ):
                continue
            symbol = f"SPY{expiry:%y%m%d}{side[0].upper()}{round(k * 1000):08d}"
            if r["symbol"] != symbol:
                continue
            if symbol in found:
                found[symbol] = None
                continue
            bid, ask = q["bid"], q["ask"]
            if not (
                0 < bid <= ask
                and bid > SLIP
                and ask - bid <= min(0.25, (bid + ask) * 0.05)
                and min(q["bid_size"], q["ask_size"], q["volume"], q["oi"]) >= 1
                and 0.01 <= q["iv"] <= 5
                and 0 < q["delta"] * (1 if side == "call" else -1) <= 1
                and min(q["vega"], q["gamma"]) >= 0
                and abs(q["spot"] / price - 1) <= 0.003
            ):
                continue
            close = _close(expiry)
            if close < end:
                continue
            found[symbol] = dict(
                q,
                contract=symbol,
                side=side,
                expiry=str(expiry),
                expiry_utc=close.isoformat(),
                dte=(expiry - t.tz_convert(ET).date()).days,
                observed=at.isoformat(),
                available=stamp(r["available"]).isoformat(),
                multiplier=100,
                deliverable=v["deliverable"],
                spread=ask - bid,
            )
        except ERRORS:
            continue
    return sorted(
        (q for q in found.values() if q), key=lambda x: (x["expiry"], x["strike"])
    )


def _intrinsic(leg, s):
    return max(0, (s - leg["strike"]) * (1 if leg["side"] == "call" else -1))


def _mark(leg, s, t, vol):
    years = (stamp(leg["expiry_utc"]) - t).total_seconds() / 31536000
    if years <= 0 or s <= 0:
        return _intrinsic(leg, s)
    sigma = max(0.001, leg["iv"] + vol) * sqrt(years)
    k = leg["strike"]
    d = log(s / k) / sigma + sigma / 2
    sign = 1 if leg["side"] == "call" else -1
    return float(sign * (s * ndtr(sign * d) - k * ndtr(sign * (d - sigma))))


def payoff(details, spot, as_of=None, iv_shift=0):
    """At expiry use intrinsic. Earlier marks are quote-anchored European changes."""
    s = _number(spot)
    if s < 0:
        raise ValueError("Negative price")
    start = stamp(details["issued_at_utc"])
    expiry = stamp(details["legs"][0]["expiry_utc"])
    t = stamp(as_of) if as_of is not None else expiry
    if not start <= t <= expiry:
        raise ValueError("Outside scenario period")
    value = (
        details["net_premium"]
        - details["costs"]
        + details["reserved_shares"] * (s - details["price"])
    )
    for leg in details["legs"]:
        mark = _intrinsic(leg, s)
        if t < expiry:
            mid = (leg["bid"] + leg["ask"]) / 2
            residual = (expiry - t) / (expiry - start)
            mark = max(
                mark,
                _mark(leg, s, t, iv_shift)
                + residual * (mid - _mark(leg, details["price"], start, 0)),
            )
            mark = max(0, mark - leg["quantity"] * leg["spread"] / 2)
        value += leg["quantity"] * mark * leg["multiplier"]
    return float(value)


def _details(name, legs, f):
    side, qty, _ = PLANS[name]
    if len(legs) != len(qty) or any(x["side"] != side for x in legs):
        raise ValueError("Leg mismatch")
    if len(legs) == 2 and (
        legs[0]["strike"] >= legs[1]["strike"]
        or legs[0]["expiry"] != legs[1]["expiry"]
        or abs(
            (stamp(legs[0]["observed"]) - stamp(legs[1]["observed"])).total_seconds()
        )
        > 2
    ):
        raise ValueError("Unmatched vertical")
    legs = [
        dict(
            x,
            quantity=q,
            action="BUY_TO_OPEN" if q == 1 else "SELL_TO_OPEN",
            premium=x["ask" if q == 1 else "bid"],
        )
        for x, q in zip(legs, qty)
    ]
    m = legs[0]["multiplier"]
    net = -m * sum(x["quantity"] * x["premium"] for x in legs)
    costs = 2 * len(legs) * (FEE + m * SLIP)
    price = _number(f["price"])
    d = dict(
        signal=name,
        symbol="SPY",
        price=price,
        legs=legs,
        net_premium=net,
        costs=costs,
        reserved_shares=m if name == CC else 0,
        issued_at_utc=f["issued_at_utc"],
        horizon=f["horizon"],
        model_version=f["model_version"],
        probability_up=f["probability_up"],
        expected_return=f["expected_return"],
        regimes=f.get("regimes", []),
        target_end_utc=f["target_end_utc"],
        size=1,
    )
    a = legs[0]["strike"]
    b = legs[-1]["strike"]
    if len(legs) == 2 and (
        not 0 < abs(net) < (b - a) * m or (net > 0) != ("CREDIT" in name)
    ):
        raise ValueError("Inconsistent premium")
    if qty[0] == -1 and net <= costs and len(legs) == 1:
        raise ValueError("Fees exceed premium")
    if name == CC:
        be = price - (net - costs) / m
    elif name == CSP:
        be = a - (net - costs) / m
    elif len(legs) == 1:
        be = a + (-net + costs) / m * (1 if side == "call" else -1)
    else:
        be = (a if side == "call" else b) - (net - costs) / m * qty[0]
    endpoints = [payoff(d, x) for x in (0, a, b)]
    if be < 0 or (name != "BUY_CALL" and max(endpoints) <= 0):
        raise ValueError("No profitable expiry state")
    loss = max(0, -min(endpoints))
    # Reserve cash before any premium proceeds, including both legs' friction.
    capital = max(0, -net) + costs
    if name == CSP:
        capital += m * a
    if "CREDIT" in name:
        capital += (b - a) * m
    target = price * (1 + f["expected_return"])
    short = next((x for x in legs if x["quantity"] < 0), None)
    proxy = None
    if short:
        years = (
            stamp(short["expiry_utc"]) - stamp(f["issued_at_utc"])
        ).total_seconds() / 31536000
        scale = short["iv"] * sqrt(years)
        proxy = float(
            ndtr(
                (log(price / short["strike"]) / scale - scale / 2)
                * (1 if side == "call" else -1)
            )
        )
    stress = payoff(d, target, stamp(f["target_end_utc"]))
    incremental = stress - d["reserved_shares"] * (target - price)
    return dict(
        d,
        incremental_pnl=incremental,
        break_even=be,
        max_loss=loss,
        max_profit=max(endpoints) if name != "BUY_CALL" else "Unbounded",
        required_cash=capital,
        scenario_spot=target,
        scenario_pnl=payoff(d, target, stamp(f["target_end_utc"])),
        itm_proxy=proxy,
        assignment_obligation=None if not short else short["strike"] * m,
        early_assignment="Exercise long hedge as a paired transaction or halt simulation"
        if len(legs) == 2
        else "Physical settlement"
        if short
        else "No short leg",
    )


def _row(name, status, reason, details=None):
    return dict(
        signal=name,
        status=status,
        reason=reason,
        eligible=details is not None and status != "Ineligible",
        generated=status == "Research signal generated",
        details=details,
    )


def evaluate(root, forecast, cash=10000, shares=0):
    """Return eight mutually alternative one-lot evaluations against unencumbered resources."""
    f = forecast or {}

    def missing(reason):
        return [
            _row(n, "Ineligible", SHARES)
            if n == CC and shares == 0
            else _row(n, "Insufficient data", reason)
            for n in PLANS
        ]

    try:
        t, end = stamp(f["issued_at_utc"]), stamp(f["target_end_utc"])
        price, p, ret, cash, shares = map(
            _number,
            (f["price"], f["probability_up"], f["expected_return"], cash, shares),
        )
        if not (
            price > 0
            and 0 <= p <= 1
            and ret > -1
            and cash >= 0
            and shares >= 0
            and shares.is_integer()
            and f["model_version"]
            and not f.get("abstained")
        ):
            raise ValueError
        if f["horizon"] == "next":
            return missing(
                "Next session starts at a future open. Await a fresh opening book and price."
            )
        close = _close(t.tz_convert(ET).date())
        opened = calendar(str(close.date()), str(close.date())).iloc[0].market_open
        if not (
            opened <= t < end <= close
            and f["horizon"] in ("5m", "15m", "30m", "60m", "remaining")
        ):
            raise ValueError
        origin = stamp(f.get("bar_end", t.floor("5min")))
        expected = (
            close
            if f["horizon"] == "remaining"
            else origin + pd.Timedelta(f["horizon"])
        )
        if not (
            origin == t.floor("5min")
            and origin > opened
            and end == expected
            and stamp(f.get("input_available", t)) <= t
            and f.get("scope", "Forward") == "Forward"
        ):
            raise ValueError
        books = _books(_history(root, t), t, end, price)
    except ERRORS:
        return missing(
            "Need a current forward forecast, expected return and a verified option book."
        )
    out = []
    for name, (side, qty, direction) in PLANS.items():
        if name == CC and shares == 0:
            out.append(_row(name, "Ineligible", SHARES))
            continue
        selected = [x for x in books if x["side"] == side]
        candidates = []
        for i, x in enumerate(selected):
            legs = selected[i : i + len(qty)]
            try:
                d = _details(name, legs, f)
            except ERRORS:
                continue
            candidates.append(d)
        if not candidates:
            out.append(
                _row(
                    name,
                    "Insufficient data",
                    "No eligible book with synchronized raw spot, Greeks, liquidity, multiplier and verified SPY deliverable.",
                )
            )
            continue
        d = min(
            candidates,
            key=lambda v: (
                v["legs"][0]["expiry"],
                sum(abs(x["strike"] - price) for x in v["legs"]),
            ),
        )
        d.update(
            cash_utilization=d["required_cash"] / cash if cash else None,
            capital_fraction=(d["required_cash"] + d["reserved_shares"] * price)
            / (cash + shares * price)
            if cash + shares
            else None,
        )
        if shares < d["reserved_shares"]:
            row = _row(name, "Ineligible", SHARES, d)
        elif cash < d["required_cash"]:
            row = _row(name, "Ineligible", CASH, d)
        elif direction * (p - 0.5) <= 0.0500000001 or direction * ret <= 0:
            row = _row(
                name,
                "Awaiting confirmation",
                "Forward direction and modeled return must agree beyond the experimental 55% threshold.",
                d,
            )
        elif d["incremental_pnl"] <= 0:
            row = _row(
                name,
                "Awaiting confirmation",
                "Target scenario does not recover premium and costs.",
                d,
            )
        else:
            row = _row(
                name,
                "Research signal generated",
                "Forward direction, movement scenario, contract checks and collateral agree. Unvalidated alternative only.",
                d,
            )
        out.append(row)
    return out


@dataclass
class OptionBook:
    """Isolated simulation. No connection to the managed paper book."""

    cash: float = 10000.0
    shares: int = 0
    positions: dict = field(default_factory=dict, init=False)

    def __post_init__(self):
        if (
            _number(self.cash) < 0
            or not _number(self.shares).is_integer()
            or self.shares < 0
        ):
            raise ValueError("Invalid resources")

    @property
    def free_cash(self):
        return self.cash - sum(
            v["required_cash"] + v["net_premium"] - v["costs"] / 2
            for v in self.positions.values()
        )

    @property
    def free_shares(self):
        return self.shares - sum(v["reserved_shares"] for v in self.positions.values())

    def open(self, key, row, root, at, filled_contracts):
        """Revalidate a later archived book. Reject incomplete or short-first fills."""
        if key in self.positions or not row["generated"] or row["signal"] not in PLANS:
            raise ValueError("Invalid entry")
        signal = row["signal"]
        f = row["details"]
        t = stamp(at)
        if not (stamp(f["issued_at_utc"]) < t < stamp(f["target_end_utc"])):
            raise ValueError("Invalid execution time")
        q = {
            v["contract"]: v
            for v in _books(
                _history(root, t), t, stamp(f["target_end_utc"]), f["price"]
            )
        }
        legs = [q[x["contract"]] for x in f["legs"]]
        if any(stamp(x["observed"]) <= stamp(f["issued_at_utc"]) for x in legs):
            raise ValueError("Need fresh execution quotes")
        d = _details(
            signal, legs, dict(f, issued_at_utc=t.isoformat(), price=legs[0]["spot"])
        )
        if [x["contract"] for x in legs] != list(filled_contracts):
            raise ValueError("Incomplete combination rejected")
        if self.free_shares < d["reserved_shares"]:
            raise ValueError(SHARES)
        if self.free_cash < d["required_cash"]:
            raise ValueError(CASH)
        if d["incremental_pnl"] <= 0:
            raise ValueError("Adverse reprice")
        self.cash += d["net_premium"] - d["costs"] / 2
        self.positions[key] = d
        return json.loads(json.dumps(d))

    def settle(self, key, spot, at, *, early=False, assigned=None):
        """Expire or resolve an early assignment as an isolated atomic event."""
        d = self.positions[key]
        expiry = stamp(d["legs"][0]["expiry_utc"])
        t = stamp(at)
        s = _number(spot)
        if s < 0 or t <= stamp(d["issued_at_utc"]) or early != (t < expiry):
            raise ValueError("Bad settlement clock")
        short = next((x for x in d["legs"] if x["quantity"] < 0), None)
        if early and (not short or assigned is not True):
            raise ValueError("No early assignment")
        if assigned is not None and type(assigned) is not bool:
            raise ValueError("Invalid assignment flag")
        if short and abs(s - short["strike"]) <= 0.01 and assigned is None:
            raise ValueError("Pin risk requires explicit assignment outcome")
        assign = bool(
            short and (_intrinsic(short, s) > 0 if assigned is None else assigned)
        )
        change = -d["costs"] / 2
        count = 0
        if short and assign and d["signal"] in (CC, CSP):
            count = short["multiplier"] * (-1 if d["signal"] == CC else 1)
            change -= short["strike"] * count
        else:
            # Automatic close of long intrinsic and simultaneous resolution of shorts.
            for leg in d["legs"]:
                if leg["quantity"] > 0 or assign:
                    change += leg["quantity"] * leg["multiplier"] * _intrinsic(leg, s)
        if self.cash + change < 0 or self.shares + count < 0:
            raise ValueError("Settlement cannot use leverage")
        self.shares += count
        self.cash += change
        del self.positions[key]
        return dict(
            assigned=assign,
            shares_change=count,
            cash_change=change,
            pnl=change
            + d["net_premium"]
            - d["costs"] / 2
            + count * s
            + d["reserved_shares"] * (s - d["price"]),
        )

    def close(self, key, root, at, spot):
        d = self.positions[key]
        t = stamp(at)
        if not stamp(d["issued_at_utc"]) < t < stamp(d["legs"][0]["expiry_utc"]):
            raise ValueError("Invalid exit clock")
        books = {
            x["contract"]: x for x in _books(_history(root, t), t, t, _number(spot))
        }
        legs = [books[x["contract"]] for x in d["legs"]]
        if (
            any(stamp(x["observed"]) <= stamp(d["issued_at_utc"]) for x in legs)
            or abs(
                (
                    stamp(legs[0]["observed"]) - stamp(legs[-1]["observed"])
                ).total_seconds()
            )
            > 2
        ):
            raise ValueError("Unmatched close")
        proceeds = sum(
            old["quantity"]
            * q["multiplier"]
            * q["bid" if old["quantity"] == 1 else "ask"]
            for old, q in zip(d["legs"], legs)
        )
        change = proceeds - d["costs"] / 2
        if (
            self.free_cash
            + d["required_cash"]
            + d["net_premium"]
            - d["costs"] / 2
            + change
            < 0
        ):
            raise ValueError(CASH)
        self.cash += change
        del self.positions[key]
        return dict(
            actions=[
                "SELL_TO_CLOSE" if x["quantity"] == 1 else "BUY_TO_CLOSE"
                for x in d["legs"]
            ],
            cash_change=change,
            pnl=proceeds
            + d["net_premium"]
            - d["costs"]
            + d["reserved_shares"] * (spot - d["price"]),
        )


def render_options(rows):
    import streamlit as st

    with st.expander("Options risk and payoff · isolated alternatives"):
        data = {r["signal"]: r for r in rows if r["signal"] in PLANS}
        if not data:
            st.caption("No options evaluations at this timestamp.")
            return
        st.dataframe(
            [
                dict(Strategy=k, Status=r["status"], Reason=r["reason"])
                for k, r in data.items()
            ],
            hide_index=True,
            width="stretch",
        )
        qualified = {
            k: r["details"]
            for k, r in data.items()
            if r.get("eligible") and r.get("details")
        }
        if not qualified:
            st.caption(
                "No eligible contract. A stale quote or missing deliverable blocks payoff and execution estimates."
            )
            return
        name = st.selectbox("Inspect payoff", list(qualified), key="fwd_payoff_choice")
        d = qualified[name]
        st.json(d, expanded=False)
        st.dataframe(d["legs"], hide_index=True, width="stretch")
        shift = (
            st.slider("IV shock in percentage points", -20, 20, 0, key="fwd_iv_shock")
            / 100
        )
        elapsed = (
            st.slider("Time to expiry elapsed (%)", 0, 99, 50, key="fwd_theta") / 100
        )
        t = stamp(d["issued_at_utc"])
        t += (stamp(d["legs"][0]["expiry_utc"]) - t) * elapsed
        prices = sorted(
            set(
                [d["price"] * (1 + i / 500) for i in range(-50, 51)]
                + [d["break_even"], d["scenario_spot"]]
                + [x["strike"] for x in d["legs"]]
            )
        )
        st.line_chart(
            pd.DataFrame(
                {
                    "Expiration P&L": [payoff(d, s) for s in prices],
                    "Pre-expiry P&L": [payoff(d, s, t, shift) for s in prices],
                    "Break-even": [0] * len(prices),
                },
                index=prices,
            ),
            x_label="SPY price",
            y_label="USD",
        )
        st.caption(
            "One contract per leg. Quote-anchored European estimates use zero carry and unchanged spread. ITM proxy measures expiry moneyness under this model. Early exercise, pin risk and partial fills may alter results."
        )
        st.caption(
            "Single terminal scenario, not expected profit. Covered calls also show the result relative to holding existing SPY shares."
        )
        st.dataframe(
            [
                {
                    "SPY": price,
                    "Expiration P&L": payoff(d, price),
                    "Compared with shares": payoff(d, price)
                    - d["reserved_shares"] * (price - d["price"])
                    if name == CC
                    else None,
                }
                for price in [0, d["price"] * 0.8, d["price"], d["price"] * 1.2]
            ],
            hide_index=True,
        )
        if len(d["legs"]) == 2:
            hedge = next(x for x in d["legs"] if x["quantity"] == 1)
            st.caption(
                f"A partial fill of the protective leg alone could cost ${hedge['ask'] * hedge['multiplier'] + d['costs'] / 4:.2f}. The simulator rejects partial combinations."
            )
        if d["assignment_obligation"]:
            st.write(
                f"Gross assignment obligation ${d['assignment_obligation']:,.2f} · short assignment can precede hedge settlement."
            )
