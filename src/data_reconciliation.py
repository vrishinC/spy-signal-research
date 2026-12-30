from collections import Counter, defaultdict
from math import isclose

from .providers.base_provider import fresh, stamp


def compare(rows, cutoff):
    groups = defaultdict(dict)
    issues = []
    counts = Counter()
    compared = 0
    contracts = defaultdict(set)
    for row in rows:
        p, k, s, t, b, session, precision = [
            row[x]
            for x in (
                "provider",
                "kind",
                "symbol",
                "observed",
                "basis",
                "session",
                "precision",
            )
        ]
        counts[p + " " + k] += 1
        v = row["values"]

        if k == "chain":
            contracts[p].add(s)
            expected = (
                "SPY"
                + stamp(v["expiration"] + "T00:00:00Z").strftime("%y%m%d")
                + {"put": "P", "call": "C"}[v["side"]]
                + f"{round(v['strike'] * 1000):08d}"
            )
            if s != expected:
                issues.append(
                    dict(
                        provider=p,
                        kind=k,
                        symbol=s,
                        time=t,
                        issue="contract identity mismatch",
                    )
                )
                continue

        def flag(issue, **extra):
            issues.append(
                dict(provider=p, kind=k, symbol=s, time=t, issue=issue, **extra)
            )

        required = {
            "equity": "open high low close volume",
            "quote": "last",
            "book": "bid ask",
            "chain": "bid ask iv strike expiration side",
            "option_history": "open close volume",
        }.get(k, "").split()
        missing = {field for field in required + list(v) if v.get(field) is None}
        if missing:
            flag("missing", fields=sorted(missing))
        if not fresh(row, cutoff):
            flag(
                row["validation"]
                if row["validation"] != "valid"
                else "stale or unavailable"
            )
            continue
        if "unknown" in (session, b, precision):
            flag(
                "unknown conventions",
                fields=[
                    field
                    for field in ("session", "basis", "precision")
                    if row[field] == "unknown"
                ],
            )
            continue
        key = (k, s, stamp(t), session, precision)
        if p in groups[key]:
            flag("duplicate")
            groups[key][p] = None
        else:
            groups[key][p] = row
    for key, group in groups.items():
        k, s, t, session, precision = key

        def discrepancy(issue, **extra):
            issues.append(
                dict(kind=k, symbol=s, time=t.isoformat(), issue=issue, **extra)
            )

        if len(group) != 2 or not all(group.values()):
            if k in ("chain", "option_history"):
                discrepancy("unmatched contract or timestamp")
            continue
        a, b = group.values()
        if a["basis"] != b["basis"]:
            discrepancy("adjustment or price basis mismatch")
            continue
        compared += 1
        for field in a["values"].keys() & b["values"].keys():
            x, y = a["values"][field], b["values"][field]
            if field in (
                "spot",
                "spot_time",
                "instrument_id",
                "snapshot_time",
                "source",
                "partial",
            ):
                continue
            if x is None or y is None:
                continue
            if isinstance(x, (int, float)) and isinstance(y, (int, float)):
                if isclose(x, y, abs_tol=1e-8):
                    continue
            elif x == y:
                continue
            discrepancy("conflict", field=field, **{a["provider"]: x, b["provider"]: y})
    return dict(
        contract_coverage={p: sorted(v) for p, v in contracts.items()},
        common_contracts=sorted(set.intersection(*contracts.values()))
        if len(contracts) > 1
        else [],
        coverage=dict(counts),
        matched=compared,
        unmatched_groups=len(groups) - compared,
        issues=issues,
    )
