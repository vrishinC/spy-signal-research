"""Robinhood market data. No brokerage or account methods."""

from math import isfinite

import pandas as pd
import pandas_market_calendars as mcal

from .base_provider import BaseProvider, Unavailable, now, observation, stamp


def number(x):
    return None if x is None else float(x)


def occ(x):
    return (
        x["chain_symbol"]
        + pd.Timestamp(x["expiration_date"]).strftime("%y%m%d")
        + {"put": "P", "call": "C"}[x["type"]]
        + f"{round(float(x['strike_price']) * 1000):08d}"
    )


class RobinhoodProvider(BaseProvider):
    name = "robinhood"

    def data(self, tool, key="results", **kwargs):
        raw, r = self.invoke("get_" + tool, kwargs)
        d = raw["structuredContent"]["data"]
        if (
            d.get("restricted")
            or d.get("not_found")
            or d.get("next")
            or d.get("next_end_time")
        ):
            raise Unavailable("restricted, missing or paginated data")
        return d[key], r

    def fetch(self, kind, symbol="SPY", **p):
        def obs(
            t, r, v, basis="as traded", session="unknown", precision="instant", ttl=120
        ):
            return observation(
                self.name, kind, symbol, t, r, basis, session, v, ttl, precision
            )

        if kind in ("equity", "index", "option_history", "technical"):
            equity = kind in ("equity", "technical")
            interval = p.get("interval", "day")
            args = dict(start_time=p["start"], end_time=p["end"], interval=interval)
            if equity:
                args.update(symbols=[symbol], adjustment_type="split")
            else:
                args.update(instrument_ids=[p["instrument_id"]])
            if kind != "index":
                args.update(bounds="regular")
            if kind == "technical":
                args.update(type="rsi", period=14, output="latest")
            tools = dict(
                equity="equity_historicals",
                technical="equity_technical_indicators",
                index="index_historicals",
                option_history="option_historicals",
            )
            results, r = self.data(tools[kind], **args)
            (x,) = results
            if x.get("next_end_time"):
                raise Unavailable("partial history")
            identifier = (
                x["occ_symbol"].replace(" ", "")
                if kind == "option_history"
                else x["symbol"]
            )
            if (
                identifier != symbol
                or x["interval"] != interval
                or (kind != "index" and x["bounds"] != "regular")
            ):
                raise ValueError()
            if kind == "technical":
                (indicator,) = x["indicators"]
                if indicator["params"]["period"] != 14 or indicator["type"] != "rsi":
                    raise ValueError()
                bars = indicator["series"]
            else:
                bars = x["bars"]
            schedule = mcal.get_calendar("NYSE").schedule(p["start"], p["end"])
            rows = []
            for bar in bars:
                if bar.get("interpolated"):
                    continue
                if kind in ("option_history", "equity") and bar["session"] != "reg":
                    raise ValueError()
                t = stamp(bar["begins_at"])
                if interval == "day" and equity:
                    if t != t.normalize():
                        raise ValueError()
                    t = schedule.loc[str(t.date()), "market_close"]
                elif interval == "5minute":
                    day = schedule.loc[str(t.tz_convert("America/New_York").date())]
                    if not (
                        day.market_open <= t < day.market_close
                        and (t - day.market_open) % pd.Timedelta(minutes=5)
                        == pd.Timedelta(0)
                    ):
                        raise Unavailable("bar outside regular exchange grid")
                    if t + pd.Timedelta(minutes=5) > r:
                        continue
                elif interval != "day":
                    raise ValueError()
                if t > r:
                    continue
                if kind == "technical":
                    v = {"rsi_14": float(bar["value"])}
                else:
                    suffix = "_value" if kind == "index" else "_price"
                    v = {
                        k: float(bar[k + suffix])
                        for k in ["open", "high", "low", "close"]
                    }
                    if "volume" in bar:
                        v["volume"] = float(bar["volume"])
                rows.append(
                    obs(
                        t,
                        r,
                        v,
                        "split adjusted"
                        if equity
                        else "index"
                        if kind == "index"
                        else "unknown",
                        "regular" if kind != "index" else "index",
                        "session"
                        if equity and interval == "day"
                        else interval + " start",
                        None,
                    )
                )
            return rows
        if kind == "quote":
            results, r = self.data("equity_quotes", symbols=[symbol])
            (x,) = results
            q = x["quote"]
            if x["symbol"] != symbol or q["symbol"] != symbol:
                raise ValueError()
            t, last, session = max(
                (stamp(q["venue_" + k + "_time"]), float(q[k + "_price"]), s)
                for k, s in [
                    ("last_trade", "regular"),
                    ("last_non_reg_trade", "extended"),
                ]
                if q.get("venue_" + k + "_time") and q.get(k + "_price")
            )
            return [
                obs(
                    t,
                    r,
                    dict(
                        last=last,
                        previous_close=number(q.get("adjusted_previous_close")),
                    ),
                    session=session,
                )
            ]
        if kind == "book":
            raw, r = self.invoke("get_equity_price_book", {"symbols": [symbol]})
            return [parse_book(raw, symbol, r)]
        if kind == "fundamentals":
            results, r = self.data(
                "equity_fundamentals", symbols=[symbol], bounds="regular"
            )
            (x,) = results
            if x["symbol"] != symbol or x["bounds"] != "regular":
                raise ValueError()
            return [
                obs(
                    r,
                    r,
                    dict(
                        market_date=x["market_date"],
                        **{
                            k: number(x.get(k))
                            for k in ["open", "volume", "pe_ratio", "average_volume"]
                        },
                    ),
                    session="regular",
                    precision="snapshot",
                )
            ]
        if kind == "index_quote":
            results, r = self.data("index_quotes", "quotes", symbols=[symbol])
            (x,) = results
            if x["symbol"] != symbol:
                raise ValueError()
            return [
                obs(
                    x["venue_timestamp"],
                    r,
                    dict(last=float(x["value"]), instrument_id=x["instrument_id"]),
                    "index",
                    "index",
                )
            ]
        if kind == "chain":
            chains, r = self.data("option_chains", "chains", underlying_symbol=symbol)
            (chain,) = [x for x in chains if x["symbol"] == symbol]
            today = now().tz_convert("America/New_York").date()
            dates = sorted(
                d for d in chain["expiration_dates"] if pd.Timestamp(d).date() > today
            )
            selected = sorted(
                {
                    min(
                        dates,
                        key=lambda d: abs((pd.Timestamp(d).date() - today).days - n),
                    )
                    for n in (1, 2, 30, 60)
                }
            )
            self.health["expiration_dates"] = dates
            instruments = {}
            for strike in range(round(p["spot"]) - 2, round(p["spot"]) + 3):
                items, _ = self.data(
                    "option_instruments",
                    "instruments",
                    chain_id=chain["id"],
                    expiration_dates=",".join(selected),
                    strike_price=f"{strike:.4f}",
                )
                for x in items:
                    if (
                        x["chain_symbol"] != symbol
                        or x["expiration_date"] not in selected
                        or float(x["strike_price"]) != strike
                    ):
                        raise ValueError()
                    instruments[x["id"]] = x
            rows = []
            for i in range(0, len(instruments), 20):
                ids = list(instruments)[i : i + 20]
                quotes, r = self.data("option_quotes", instrument_ids=ids)
                for entry in quotes:
                    q = entry["quote"]
                    key = q["instrument_id"]
                    x = instruments[key]
                    v = dict(
                        instrument_id=key,
                        expiration=x["expiration_date"],
                        strike=float(x["strike_price"]),
                        side=x["type"],
                        spot=p["spot"],
                        spot_time=p["spot_time"],
                        source="option quote",
                        partial=True,
                    )
                    for field in [
                        "delta",
                        "gamma",
                        "vega",
                        "rho",
                        "theta",
                        "volume",
                        "open_interest",
                        "bid_price",
                        "ask_price",
                        "mark_price",
                        "implied_volatility",
                    ]:
                        v[
                            {"implied_volatility": "iv", "open_interest": "oi"}.get(
                                field, field.removesuffix("_price")
                            )
                        ] = number(q.get(field))
                    rows.append(
                        observation(
                            self.name,
                            "chain",
                            occ(x),
                            q["updated_at"],
                            r,
                            "quoted",
                            "unknown",
                            v,
                            120,
                            "quote update",
                        )
                    )
            self.health["missing_quotes"] = len(instruments) - len(rows)
            return rows
        raise Unavailable("unsupported capability")


def parse_book(raw, symbol, retrieved):
    """Preserve failure categories without logging vendor response or account data."""
    try:
        data = raw["structuredContent"]["data"]
        if data.get("restricted") or data.get("not_found"):
            raise Unavailable("book restricted or not found")
        if data.get("next") or data.get("next_end_time"):
            raise Unavailable("partial price book")
        books = data["books"]
        if not books:
            raise Unavailable("book unavailable")
        if len(books) != 1 or books[0]["symbol"] != symbol:
            raise Unavailable("book symbol or cardinality mismatch")
        book = books[0]
        t = stamp(book["updated_at"])
        if t > stamp(retrieved):
            raise Unavailable("book timestamp after receipt")
        levels = {}
        for side, select in (("bids", max), ("asks", min)):
            prices = [float(item["price"]) for item in book[side]]
            if not prices:
                raise Unavailable("book missing " + side)
            if any(not isfinite(x) or x <= 0 for x in prices):
                raise Unavailable("invalid book price")
            levels[side[:-1]] = select(prices)
        status = (
            "valid" if levels["bid"] <= levels["ask"] else "crossed or invalid book"
        )
        return observation(
            "robinhood",
            "book",
            symbol,
            t,
            retrieved,
            "as traded",
            "unknown",
            levels,
            ttl=120,
            status=status,
        )
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
        raise Unavailable("book schema or timestamp invalid") from None
