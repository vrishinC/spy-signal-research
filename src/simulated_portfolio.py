"""Hypothetical long/cash SPY, one share, no order routing."""

from .providers.base_provider import fresh, now, stamp
from .research_forecast import DATA, publish


def simulate(records, rows, initial=10000.0, fee=0.005, bps=1, root=DATA):
    if min(fee, bps) < 0 or initial <= 0:
        raise ValueError()
    cash = peak = benchmark = initial
    trades = []
    curve = []
    pending = []
    t = now()
    for f in sorted(records, key=lambda x: x["target_date"]):
        day = f["target_date"]
        if not f["prospective_eligible"] or not stamp(f["issued_at_utc"]) < stamp(
            f["target_open_utc"]
        ):
            continue
        path = root / "simulation_inputs" / (day + ".json")
        candidates = [
            x
            for x in rows
            if x["provider"] == "robinhood"
            and x["kind"] == "equity"
            and x["symbol"] == "SPY"
            and x["precision"] == "session"
            and x["session"] == "regular"
            and x["basis"] == "split adjusted"
            and stamp(x["observed"]) == stamp(f["target_close_utc"])
            and fresh(x, t)
        ]
        if path.exists():
            import json

            row = json.loads(path.read_text())
        elif len(candidates) == 1 and stamp(f["target_close_utc"]) <= t:
            v = candidates[0]["values"]
            if (
                not 0
                < float(v["low"])
                <= min(float(v["open"]), float(v["close"]))
                <= max(float(v["open"]), float(v["close"]))
                <= float(v["high"])
            ):
                raise ValueError("invalid prices")
            row = publish(path, candidates[0])
        else:
            pending.append(day)
            continue
        op, cl = [float(row["values"][k]) for k in ["open", "close"]]
        benchmark += cl - op
        slip = bps / 10000
        if f["probability_up"] > 0.5 and cash >= op * (1 + slip) + fee:
            for side, mid, direction, position, at in [
                ("BUY", op, 1, 1, f["target_open_utc"]),
                ("SELL", cl, -1, 0, f["target_close_utc"]),
            ]:
                price = mid * (1 + direction * slip)
                cash -= direction * price + fee
                trades.append(
                    dict(
                        mode="SIMULATED",
                        symbol="SPY",
                        time=at,
                        side=side,
                        shares=1,
                        price=price,
                        fee=fee,
                        slippage=mid * slip,
                        cash=cash,
                        position=position,
                        exposure=position * mid,
                        value=cash + position * mid,
                    )
                )
        peak = max(peak, cash)
        curve.append(
            dict(date=day, value=cash, benchmark=benchmark, drawdown=cash / peak - 1)
        )
    return dict(
        mode="SIMULATED • completed sessions only",
        cash=cash,
        pnl=cash - initial,
        position=0,
        exposure=0,
        costs=sum(x["fee"] + x["slippage"] for x in trades),
        orders=trades,
        curve=curve,
        pending=pending,
    )
