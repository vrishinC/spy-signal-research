import math

from ..nexus_live import LiveDataError
from .base_provider import Unavailable, fresh, now


class ProviderManager:
    def __init__(self, *providers):
        self.providers = {p.name: p for p in providers}
        self.audit = []

    def get(self, kind, primary, fallback=None, **params):
        for name in [primary] + ([fallback] if fallback else []):
            entry = {
                "kind": kind,
                "provider": name,
                "fallback": name != primary,
                **params,
            }
            self.audit.append(entry)
            try:
                rows = self.providers[name].fetch(kind, **params)
                if not rows:
                    raise Unavailable("no observations")
                for row in rows:
                    v = row["values"]
                    if any(
                        isinstance(x, float) and not math.isfinite(x)
                        for x in v.values()
                    ):
                        raise ValueError()
                    if kind == "equity":
                        o, h, l, c, vol = [
                            float(v[k])
                            for k in ("open", "high", "low", "close", "volume")
                        ]
                        if not 0 < l <= min(o, c) <= max(o, c) <= h or vol < 0:
                            raise ValueError()
                    if kind == "chain":
                        if v["side"] not in ("put", "call") or not v["strike"] > 0:
                            raise ValueError()
                        from datetime import date

                        date.fromisoformat(v["expiration"])
                    if kind == "quote" and not float(v["last"]) > 0:
                        raise ValueError()
                    if (
                        v.get("bid") is not None
                        and v.get("ask") is not None
                        and not 0 <= v["bid"] <= v["ask"]
                    ):
                        row["validation"] = "crossed or invalid book"
                entry.update(
                    count=len(rows),
                    first=min(x["observed"] for x in rows),
                    last=max(x["observed"] for x in rows),
                )
                if (
                    kind == "quote"
                    and not fresh(rows[0], now())
                    and name == primary
                    and fallback
                ):
                    entry["error"] = "stale quote"
                    continue
                return rows
            except Unavailable as ex:
                entry["error"] = str(ex)
            except (
                ValueError,
                KeyError,
                IndexError,
                TypeError,
                LiveDataError,
                AttributeError,
                OverflowError,
            ):
                entry["error"] = "schema or data validation failed"
        return []
