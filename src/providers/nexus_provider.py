import csv
import io
import re

import pandas as pd
import pandas_market_calendars as mcal
from direction_model import read_prices

from ..nexus_live import structured_result
from .base_provider import BaseProvider, Unavailable, now, observation, stamp


class NexusProvider(BaseProvider):
    name = "nexustrade"

    def fetch(self, kind, symbol="SPY", **p):
        if kind in ("equity", "option_history"):
            option = kind == "option_history"
            key = "option_contracts" if option else "symbols"
            raw, r = self.invoke(
                "get_price_history",
                {
                    key: [symbol],
                    "start_date": p["start"],
                    "end_date": p["end"],
                    "page": 1,
                    "page_size": 5000,
                },
            )
            text = "\n".join(b["text"] for b in raw["content"] if b["type"] == "text")
            if not re.search(r"page 1/1\b", text) or f"## {symbol} (" not in text:
                raise Unavailable("missing or partial history")
            header = "date,open,high,low,close,volume," + (
                "bid_close,ask_close,mark,mark_source,source"
                if option
                else "unadjusted_close"
            )
            lines = text.splitlines()
            if lines.count(header) != 1:
                raise Unavailable("unexpected history columns")
            body = lines[lines.index(header) + 1 :]
            rows = list(csv.DictReader([header] + [x for x in body if x.strip()]))
            if not rows:
                raise Unavailable("empty history")
            if not option:
                read_prices(io.StringIO("\n".join([header] + body)))
            schedule = mcal.get_calendar("NYSE").schedule(p["start"], p["end"])
            out = []
            for row in rows:
                t = schedule.loc[row.pop("date"), "market_close"]
                values = {
                    k: (
                        v if k in ("mark_source", "source") else float(v) if v else None
                    )
                    for k, v in row.items()
                }
                if t <= r:
                    out.append(
                        observation(
                            self.name,
                            kind,
                            symbol,
                            t,
                            r,
                            "as traded" if option else "split adjusted",
                            "regular",
                            values,
                            precision="session",
                        )
                    )
            return out
        if kind == "quote":
            t = now()
            raw, r = self.invoke(
                "get_intraday_prices",
                dict(
                    symbols=[symbol],
                    start=(t - pd.Timedelta(hours=23)).isoformat(),
                    end=t.isoformat(),
                    interval="5min",
                    include_extended_hours=True,
                ),
            )
            data = structured_result(raw, "getIntradayPrices")
            (item,) = [x for x in data["instruments"] if x["symbol"] == symbol]
            last = item["last"]
            return [
                observation(
                    self.name,
                    kind,
                    symbol,
                    last["at"],
                    r,
                    "unknown",
                    last.get("session", "unknown"),
                    dict(last=float(last["price"])),
                    120,
                )
            ]
        if kind == "chain":
            center = round(p["spot"])
            raw, r = self.invoke(
                "get_options_chain",
                dict(
                    symbol=symbol,
                    request_type="chain",
                    min_days_to_expiration=p.get("minimum", 0),
                    max_days_to_expiration=p.get("maximum", 3),
                    strike_min=center - 2,
                    strike_max=center + 2,
                ),
            )
            d = structured_result(raw, "optionsChainData")["optionsChainData"]
            if d["symbol"] != symbol or not d["requestSatisfied"]:
                raise Unavailable("chain incomplete")
            snap = d["snapshot"]
            ref = d["optionsChainRef"]
            rows = []
            for page in range(1, 6):
                raw, r = self.invoke(
                    "get_options_chain",
                    dict(
                        request_type="saved_snapshot",
                        options_chain_ref=ref,
                        page=page,
                        page_size=25,
                    ),
                )
                data = structured_result(raw, "optionsChainData")["optionsChainData"]
                if (
                    data["optionsChainRef"] != ref
                    or data["snapshot"]["fetchedAt"] != snap["fetchedAt"]
                ):
                    raise Unavailable("snapshot mismatch")
                rows.extend(data["sampleContracts"])
                if not data["snapshotRead"]["remainingCount"]:
                    break
            if len(set(x["symbol"] for x in rows)) != snap["savedContractCount"]:
                raise Unavailable("partial snapshot")
            return [self.contract(x, snap, r) for x in rows]
        raise Unavailable("unsupported capability")

    def contract(self, x, snap, r):
        book = (
            x["hasTwoSidedBook"] is True
            and x["quoteSource"] != "fmv"
            and stamp(x["quoteTime"]).year > 1970
        )
        v = dict(
            strike=x["strikePrice"],
            expiration=x["expirationDate"],
            side=x["optionType"],
            spot=snap["underlyingPrice"],
            source=x["quoteSource"],
            mark=x.get("mid"),
            volume=x.get("volume"),
            oi=x.get("openInterest"),
            iv=x.get("impliedVolatility"),
            delta=x.get("delta"),
            snapshot_time=snap["fetchedAt"],
            partial=bool(snap.get("incomplete")),
        )
        if book:
            v.update(bid=x["bid"], ask=x["ask"])
        return observation(
            self.name,
            "chain",
            x["symbol"].removeprefix("O:"),
            x["quoteTime"] if book else snap["fetchedAt"],
            r,
            "quoted" if book else "snapshot only",
            "unknown",
            v,
            120,
            "instant" if book else "snapshot",
            "valid" if book else "unverified book",
        )
