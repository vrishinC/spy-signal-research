"""Run once with python -m src.market_monitor. All times serialized in UTC."""

import argparse
import fcntl
import os
import time
from contextlib import contextmanager
import json

import pandas as pd

from .data_reconciliation import compare
from .live import atomic_json, market_state
from .providers.base_provider import Gateway, fresh, now, stamp
from .providers.nexus_provider import NexusProvider
from .providers.provider_manager import ProviderManager
from .providers.robinhood_provider import RobinhoodProvider
from .research_forecast import DATA, ROOT, evaluate, history, issue, publish
from .technical_indicators import indicators

N = "nexustrade"
R = "robinhood"


def options(rows, t):
    groups = {}
    for x in rows:
        if x["kind"] != "chain" or x["validation"] not in ("valid", "unverified book"):
            continue
        v = x["values"]
        groups.setdefault((x["provider"], v["expiration"]), []).append(x)
    out = []
    for (provider, date), items in sorted(groups.items()):
        dte = (pd.Timestamp(date).date() - t.tz_convert("America/New_York").date()).days
        df = pd.DataFrame([x["values"] for x in items])
        atm = min(df.strike, key=lambda k: abs(k - df.spot.iloc[0]))
        summary = dict(
            provider=provider,
            expiration=date,
            dte=dte,
            segment="short" if dte <= 7 else "longer",
            contracts=len(items),
            strikes=sorted(set(df.strike)),
            atm=float(atm),
            fresh_books=0,
        )
        for field in ("volume", "oi"):
            val = df[field].sum(min_count=1)
            if pd.notna(val):
                summary[field] = float(val)
        eligible = [
            x["values"]
            for x in items
            if fresh(x, t)
            and x["values"].get("iv") is not None
            and x["values"]["iv"] > 0
            and x["values"].get("bid")
            and x["values"].get("ask")
            and x["values"].get("spot_time")
            and 0 < x["values"]["bid"] <= x["values"]["ask"]
            and stamp(x["values"]["spot_time"]) <= t
            and (t - stamp(x["values"]["spot_time"])).total_seconds() <= 120
            and abs(
                (stamp(x["values"]["spot_time"]) - stamp(x["observed"])).total_seconds()
            )
            <= 120
        ]
        if eligible and dte >= 0:
            valid = pd.DataFrame(eligible)
            summary.update(
                fresh_books=len(valid),
                median_spread=float((valid.ask - valid.bid).median()),
            )
            for side in ("put", "call"):
                for label, mask in [
                    ("atm", valid.strike == atm),
                    (
                        "wing",
                        valid.strike < atm if side == "put" else valid.strike > atm,
                    ),
                ]:
                    values = valid.loc[(valid.side == side) & mask, "iv"].dropna()
                    if len(values):
                        summary[label + "_" + side + "_iv"] = float(values.median())
            if "wing_put_iv" in summary and "wing_call_iv" in summary:
                summary["wing_put_minus_call_iv"] = (
                    summary["wing_put_iv"] - summary["wing_call_iv"]
                )
        out.append(summary)
    return out


def collect(manager):
    rows = []

    def get(*args, **kw):
        result = manager.get(*args, **kw)
        rows.extend(result)
        return result

    t = now()
    clock = market_state(t)
    end = clock["expected_completed"]
    start = str((pd.Timestamp(end) - pd.Timedelta(days=480)).date())
    span = dict(start=start, end=end)
    for provider in [N, R]:
        daily = get("equity", provider, **span)
        if provider == N and daily:
            frame = pd.DataFrame(
                [x["values"] for x in daily], index=[x["observed"] for x in daily]
            ).sort_index()
            rsi = indicators(frame).rsi_14
            rows.extend(
                [
                    {
                        **x,
                        "kind": "technical",
                        "values": dict(rsi_14=float(rsi.loc[x["observed"]])),
                    }
                    for x in daily
                    if pd.notna(rsi.loc[x["observed"]])
                ]
            )
        get(
            "equity",
            provider,
            symbol="QQQ",
            start=str((pd.Timestamp(end) - pd.Timedelta(days=15)).date()),
            end=end,
        )
    get("technical", R, **span)
    get("equity", R, interval="5minute", start=end, end=end)
    get("fundamentals", R)
    for sym in ["VIX", "SPX"]:
        ix = get("index_quote", R, symbol=sym)
        if ix:
            get(
                "index",
                R,
                symbol=sym,
                instrument_id=ix[0]["values"]["instrument_id"],
                **span,
            )
    for provider in [N, R]:
        get("quote", provider, symbol="QQQ")
        q = get("quote", provider)
        if provider == R:
            get("book", R)
        if not q:
            continue
        chain = get(
            "chain", provider, spot=q[0]["values"]["last"], spot_time=q[0]["observed"]
        )
        if provider == R and chain:
            for side in ["call", "put"]:
                candidates = [x for x in chain if x["values"]["side"] == side]
                if not candidates:
                    continue
                x = min(
                    candidates,
                    key=lambda x: (
                        abs(
                            (
                                pd.Timestamp(x["values"]["expiration"])
                                - pd.Timestamp(end)
                            ).days
                            - 2
                        ),
                        abs(x["values"]["strike"] - q[0]["values"]["last"]),
                    ),
                )
                get(
                    "option_history",
                    R,
                    symbol=x["symbol"],
                    instrument_id=x["values"]["instrument_id"],
                    start=end,
                    end=end,
                    interval="5minute",
                )
                get(
                    "option_history",
                    N,
                    symbol=x["symbol"],
                    start=str((pd.Timestamp(end) - pd.Timedelta(days=7)).date()),
                    end=end,
                )
    return rows


@contextmanager
def collector_lock(root=DATA):
    root.mkdir(exist_ok=True, parents=True)
    with (root / "collector.lock").open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("A collector already owns this data directory") from None
        yield


def run(settle_minutes=5):
    with collector_lock():
        _collect_once(settle_minutes)


def _collect_once(settle_minutes=5):
    if not 5 <= settle_minutes <= 240:
        raise ValueError("cutoff must be 5 to 240 minutes after close")
    gateway = Gateway()
    try:
        pro = [NexusProvider(gateway), RobinhoodProvider(gateway)]
        manager = ProviderManager(*pro)
        rows = collect(manager)
    finally:
        gateway.client.close()
    t = now()
    clock = market_state(t)
    snapshot = t.strftime("%Y%m%dT%H%M%S%fZ")
    quality = compare(rows, t)
    for request in manager.audit:
        if (
            request.get("kind") == "equity"
            and request.get("count")
            and request["last"][:10] != clock["expected_completed"]
        ):
            quality["issues"].append(
                dict(
                    kind="equity",
                    symbol=request.get("symbol", "SPY"),
                    provider=request["provider"],
                    issue="missing latest completed session",
                    time=clock["expected_completed"],
                )
            )
    opt = options(rows, t)
    status = {p.name: p.health for p in pro}
    report = dict(
        snapshot=snapshot,
        retrieved=t.isoformat(),
        market=clock["state"],
        expected=clock["expected_completed"],
        providers=status,
        requests=manager.audit,
        quality=quality,
        options=opt,
        rows=rows,
    )
    for provider in pro:
        provider.health["errors"].extend(
            x["kind"] + " • " + x["error"]
            for x in manager.audit
            if x.get("error") and x["provider"] == provider.name
        )
    publish(DATA / "snapshots" / (snapshot + ".json"), report)
    forecasts = []
    close = clock["schedule"].loc[clock["expected_completed"], "market_close"]
    context = {
        "options": [s for s in opt if s["fresh_books"]],
        "volatility": [
            x
            for x in rows
            if x["symbol"] == "VIX" and x["kind"] == "index_quote" and fresh(x, t)
        ],
    }
    if t >= close + pd.Timedelta(minutes=settle_minutes):
        for provider in [N, R]:
            daily = [
                x
                for x in rows
                if x["kind"] == "equity"
                and x["symbol"] == "SPY"
                and x["provider"] == provider
                and x["precision"] == "session"
            ]
            result = issue(daily, snapshot, context)
            forecasts.append(dict(source=provider, **result))
            if result["status"] == "research_only":
                break
    else:
        forecasts.append(
            dict(status="unavailable_data", reason="before configured cutoff")
        )
    report.update(attempts=forecasts, performance=evaluate(rows))
    from .simulated_portfolio import simulate

    report["simulation"] = simulate(history(), rows)
    atomic_json(DATA / "latest.json", report)
    if os.environ.get("OPTIONSSIGNAL_MANAGED"):
        print(
            json.dumps(
                dict(snapshot=snapshot, rows=len(rows), matched=quality["matched"])
            ),
            flush=True,
        )
        return
    print(
        json.dumps(
            dict(
                snapshot=snapshot,
                providers=status,
                requests=manager.audit,
                matched=quality["matched"],
                attempts=forecasts,
            ),
            indent=2,
        )
    )


def pending_settlement(completed, root=DATA):
    """Keep looking for independent outcome and simulation inputs within the feed window."""
    from datetime import date, timedelta

    earliest = (date.fromisoformat(completed) - timedelta(days=480)).isoformat()
    return any(
        earliest <= path.stem <= completed
        and any(
            not (root / folder / path.name).exists()
            for folder in ("outcomes", "simulation_inputs")
        )
        for path in (root / "forecasts").glob("*.json")
    )


def wait_until(deadline):
    """Recheck UTC after wake instead of sleeping through an overdue collection."""
    while (seconds := (deadline - now()).total_seconds()) > 0:
        time.sleep(min(10, seconds))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--settle-minutes", type=int, default=5)
    parser.add_argument(
        "--watch",
        action="store_true",
        help="Collect at each exchange close plus delay, retry until next open",
    )
    args = parser.parse_args()
    if (ROOT / ".agent_state/managed.json").exists():
        parser.error("Collection is managed by launchd. Use make status.")
    if not args.watch:
        run(args.settle_minutes)
    else:
        from .live import next_session

        if not 5 <= args.settle_minutes <= 240:
            parser.error("invalid delay")
        with collector_lock():
            while True:
                t = now()
                clock = market_state(t)
                date = clock["expected_completed"]
                target, opened, closed = next_session(date, t)
                due = clock["schedule"].loc[date, "market_close"] + pd.Timedelta(
                    minutes=args.settle_minutes
                )
                status = dict(
                    pid=os.getpid(), at=t.isoformat(), expected_completed=date
                )
                heartbeat = DATA / "operations" / "collector.json"
                if t < due:
                    wait = (due - t).total_seconds()
                elif (
                    t < opened
                    and not (
                        DATA / "forecasts" / (str(target.date()) + ".json")
                    ).exists()
                ) or pending_settlement(date):
                    atomic_json(heartbeat, dict(status, state="collecting"))
                    try:
                        _collect_once(args.settle_minutes)
                    except Exception as exc:
                        status["error"] = type(exc).__name__
                        print("Collector unavailable", type(exc).__name__, flush=True)
                    wait = 900
                else:
                    wait = (
                        closed + pd.Timedelta(minutes=args.settle_minutes) - t
                    ).total_seconds()
                wait = max(1, min(wait, 900))
                checked = now()
                deadline = checked + pd.Timedelta(seconds=wait)
                status.update(
                    state="waiting",
                    checked=checked.isoformat(),
                    next_check=deadline.isoformat(),
                )
                atomic_json(heartbeat, status)
                wait_until(deadline)
