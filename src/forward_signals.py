"""Experimental research rules. No broker or production book interface."""

from dataclasses import dataclass
import math
import pandas as pd
from .providers.base_provider import stamp

HORIZONS = {
    "5m": "Next 5 minutes",
    "15m": "Next 15 minutes",
    "30m": "Next 30 minutes",
    "60m": "Next 60 minutes",
    "remaining": "Remaining session",
    "next": "Next session · open to close",
}
KINDS = {
    "BUY_SPY": "equityUp",
    "SELL_SPY": "equityDown",
    "BUY_CALL": "longCall",
    "BUY_PUT": "longPut",
    "SELL_COVERED_CALL": "covered",
    "SELL_CASH_SECURED_PUT": "secured",
    "BULL_CALL_SPREAD": "bullCall",
    "BEAR_PUT_SPREAD": "bearPut",
    "BULL_PUT_CREDIT_SPREAD": "bullPut",
    "BEAR_CALL_CREDIT_SPREAD": "bearCall",
    "CLOSE_POSITION": "exit",
    "TAKE_PROFIT": "profit",
    "STOP_LOSS": "stop",
    "HOLD": "hold",
    "NO_TRADE": "wait",
    "ABSTAIN": "abstain",
}


@dataclass(frozen=True)
class Config:
    confidence: float = 0.55
    persistence: int = 1
    cooldown: int = 0
    hysteresis: float = 0.02
    expiration: int = 15


def transitions(rows, cfg=Config(), low=0.45, high=0.55):
    """Filter only the rendered glyphs. Track every issue before UI filtering."""
    states = {}
    out = {}
    for r in sorted(rows, key=lambda x: stamp(x["issued_at_utc"])):
        t = stamp(r["issued_at_utc"])
        key = (r.get("model_version"), r.get("horizon"), r.get("target_date"))
        s, last, candidate, n, changed = states.get(
            key, ("unavailable", None, None, 0, None)
        )
        if last is not None and (t - last) > pd.Timedelta(minutes=cfg.expiration):
            s, candidate, n, changed = "unavailable", None, 0, None
        p = r.get("probability_up")
        upper = max(high, cfg.confidence)
        lower = min(low, 1 - cfg.confidence)
        if r.get("abstained"):
            new = "abstain"
        elif p is None or not 0 <= p <= 1:
            new = "unavailable"
        elif p >= upper:
            new = "bull"
        elif p <= lower:
            new = "bear"
        elif s == "bull" and p >= max(0.5, upper - cfg.hysteresis):
            new = s
        elif s == "bear" and p <= min(0.5, lower + cfg.hysteresis):
            new = s
        else:
            new = "neutral"
        n = n + 1 if new == candidate else 1
        candidate = new
        immediate = new in ("unavailable", "abstain")
        if (s != new or last is None) and (
            immediate
            or (
                n >= cfg.persistence
                and (
                    changed is None or t - changed >= pd.Timedelta(minutes=cfg.cooldown)
                )
            )
        ):
            s = new
            changed = t
            out[r["forecast_id"]] = s
        states[key] = (s, t, candidate, n, changed)
    return out


@dataclass(frozen=True)
class Rule:
    threshold: float = 0.55
    cost: float = 0.0003  # one way
    stop: float = 0.0075
    take: float = 0.015
    allocation: float = 0.20
    volume: float = 0.8
    require_trend: bool = True


def equity(r, position=0, basis=None, cash=10000, rule=Rule()):
    """No short sales. A decision can only be executed at a later observation."""

    def decision(signal, reason, eligible=False, qty=0):
        return dict(
            signal=signal,
            reason=reason,
            eligible=eligible,
            generated=bool(qty),
            quantity=qty,
            side=("Buy to open" if signal == "BUY_SPY" else "Sell to close")
            if qty
            else None,
            status="Research signal generated"
            if qty
            else "Insufficient data"
            if signal == "ABSTAIN"
            else "Awaiting confirmation",
        )

    if not r or r.get("horizon") not in HORIZONS:
        return decision("ABSTAIN", "Requires a forward target")
    if (
        position > 0
        and r.get("issued_at_utc")
        and r.get("target_end_utc")
        and stamp(r["issued_at_utc"]) >= stamp(r["target_end_utc"])
    ):
        return decision(
            "CLOSE_POSITION", "Horizon matured · close long", True, position
        )
    if r.get("horizon") == "5m" or (
        r.get("entry_utc") and stamp(r["entry_utc"]) >= stamp(r["target_end_utc"])
    ):
        return decision("ABSTAIN", "First executable five-minute mark is at maturity")
    x = r.get("technical", r)
    fields = ("trend_sign", "rsi", "volume_ratio", "macd", "vwap_gap")
    if not all(
        v is not None and math.isfinite(float(v))
        for v in [
            r.get("probability_up"),
            r.get("expected_return"),
            r.get("price"),
            *[x.get(k) for k in fields],
        ]
    ):
        return decision("ABSTAIN", "Incomplete price, forecast or technical evidence")
    price = r["price"]
    if price <= 0 or not 0 <= r["probability_up"] <= 1:
        return decision("ABSTAIN", "Invalid forecast or price")
    if position > 0:
        if not basis:
            return decision("ABSTAIN", "Missing cost basis")
        if price <= basis * (1 - rule.stop):
            return decision("STOP_LOSS", "Loss guard breached", True, position)
        if price >= basis * (1 + rule.take):
            return decision("TAKE_PROFIT", "Profit threshold reached", True, position)
        if r["probability_up"] <= 1 - rule.threshold or x["trend_sign"] < 0:
            return decision(
                "SELL_SPY", "Close long on adverse probability or trend", True, position
            )
        return decision("HOLD", "Long remains within limits", True)
    checks = {
        "Probability": r["probability_up"] >= rule.threshold,
        "Return exceeds round-trip cost": r["expected_return"] > 2 * rule.cost,
        "Trend": not rule.require_trend or x["trend_sign"] > 0,
        "Momentum": x["rsi"] >= 50 and x["macd"] > 0,
        "Volume": x["volume_ratio"] >= rule.volume,
        "VWAP or breakout": x["vwap_gap"] >= 0 or x.get("breakout") == 1,
    }
    qty = math.floor(min(cash, 10000 * rule.allocation) / (price * (1 + rule.cost)))
    checks["Cash and concentration"] = qty >= 1
    detail = " · ".join(k + (" ✓" if v else " ×") for k, v in checks.items())
    return (
        decision("BUY_SPY", detail, True, qty)
        if all(checks.values())
        else decision("NO_TRADE", detail, True)
    )


def event(r, d):
    return dict(
        id="research:" + r["forecast_id"] + ":" + d["signal"],
        time=stamp(r["issued_at_utc"]).timestamp(),
        kind=KINDS[d["signal"]],
        name=d["signal"].replace("_", " ") + " · research",
        detail=d["reason"],
    )


def evaluate_equity(rows, rule=Rule()):
    """Independent non-overlapping, fully funded round trips, matched entry to maturity."""
    trades = []
    equity_value = 10000.0
    until = None
    for r in sorted(rows, key=lambda q: stamp(q["bar_end"])):
        if until is not None and stamp(r["bar_end"]) < until:
            continue
        d = equity(r, cash=equity_value, rule=rule)
        if not d["generated"]:
            continue
        entry = r["entry_price"]
        exit_price = r["exit_price"]
        if not (
            0 < entry
            and 0 < exit_price
            and stamp(r["bar_end"]) < stamp(r["entry_utc"]) < stamp(r["target_end_utc"])
        ):
            continue
        qty = min(
            d["quantity"],
            math.floor(
                min(equity_value, rule.allocation * 10000) / (entry * (1 + rule.cost))
            ),
        )
        if qty <= 0:
            continue
        until = stamp(r["target_end_utc"])
        fees = qty * (entry + exit_price) * rule.cost
        pnl = qty * (exit_price - entry) - fees
        equity_value += pnl
        trades.append(
            dict(
                entry=r["entry_utc"],
                exit=r["target_end_utc"],
                qty=qty,
                price=entry,
                proceeds=exit_price,
                pnl=pnl,
                cost=fees,
                equity=equity_value,
                regime=r.get("regime"),
                session=r["session"],
            )
        )
    return trades
