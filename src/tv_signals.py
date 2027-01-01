"""As-issued chart events. Display decisions never feed the paper ledger."""

from bisect import bisect_left
from math import ceil
from .providers.base_provider import stamp

KINDS = {
    "bull": "Bullish",
    "bear": "Bearish",
    "neutral": "Neutral",
    "abstain": "Abstention",
}


def pct(value):
    if value is None:
        return "—"
    if 0 < value < 0.0001:
        return "<0.01%"
    if 0.9999 < value < 1:
        return ">99.99%"
    return f"{value:.2%}"


def kind(row, low, high):
    p = row.get("probability_up")
    if p is None or row.get("abstained"):
        return "abstain"
    return "bull" if p >= high else "bear" if p <= low else "neutral"


def ranked(row):
    return sorted(
        (row.get("contributions_log_odds") or {}).items(),
        key=lambda item: abs(item[1]),
        reverse=True,
    )


def issue(row):
    return stamp(row.get("issued_at_utc") or row["cutoff"])


def describe(row):
    p = row.get("probability_up")
    b = row.get("baseline_probability")
    delta = f"{100 * (p - b):+.2f} pp" if b is not None and p is not None else "—"
    impacts = ", ".join(f"{k} {v:+.3f}" for k, v in ranked(row)[:3]) or "—"
    label = {1: "Up", 0: "Down / flat"}.get(row.get("outcome"), "Unavailable")
    return "\n".join(
        [
            str(row["forecast_id"]),
            f"{issue(row).isoformat()} · {row.get('horizon') or row.get('reason', '—')}",
            f"SPY {row.get('price') or '—'} · Up {pct(p)} · Down / flat {pct(None if p is None else 1 - p)} · Baseline {pct(b)} · Δ {delta}",
            f"{row.get('model', '—')} · {row.get('model_version', '—')}",
            "Regime "
            + (", ".join(row.get("regimes") or []) or "—")
            + " · Log odds "
            + impacts,
            f"{row.get('data_quality', '—')} · Eligible {row.get('eligible', False)} · Outcome {label}",
        ]
    )


def filtered(
    rows, low, high, kinds, confidence=(50, 100), model=None, regime=None, result=None
):
    for row in rows:
        classification = kind(row, low, high)
        p = row.get("probability_up")
        if classification not in kinds:
            continue
        if model and row.get("model_version") != model:
            continue
        if regime and regime not in (row.get("regimes") or []):
            continue
        if p is not None and not confidence[0] <= 100 * max(p, 1 - p) <= confidence[1]:
            continue
        if result:
            if p is None or row.get("outcome") is None:
                continue
            if ((p >= 0.5) == bool(row["outcome"])) != (result == "Correct"):
                continue
        yield row


def add_forecasts(payload, rows, low=0.45, high=0.55, probability=True, markers=True):
    times = [b["time"] for b in payload["candles"]]
    if not times:
        return
    groups = {}
    for row in rows:
        t = ceil(issue(row).timestamp())
        k = kind(row, low, high)
        if markers:
            payload["events"].append(
                dict(
                    id=row["forecast_id"],
                    time=issue(row).timestamp(),
                    kind=k,
                    name=row["scope"] + " · " + KINDS[k],
                    detail=describe(row),
                )
            )
        if not probability or k == "abstain":
            continue
        p = row["probability_up"]
        group = (row["scope"], row.get("model_version") or "unknown")
        groups.setdefault(group, []).append((t, p, row.get("baseline_probability")))
    if not groups:
        return
    payload["probabilityBand"] = dict(low=100 * low, high=100 * high)
    for (scope, version), samples in groups.items():
        data = {}
        for t, p, b in sorted(samples):
            i = bisect_left(times, t)
            anchor = times[i] if i < len(times) else t
            # Avoid merging distinct issuances inside a coarser candle.
            if anchor in data:
                old = data.pop(anchor)
                data[old[0]] = old
            data[anchor] = (t, p, b)
        pane = scope + " probability · " + version[:7]
        series = [
            ("Up %", "#54e4bd", lambda p, b: p),
            ("Down / flat %", "#ff8892", lambda p, b: 1 - p),
            ("Prior", "#b59bfc", lambda p, b: b),
            ("Bull", "#6fa9d6", lambda p, b: high),
            ("Bear", "#e9b55f", lambda p, b: low),
        ]
        for name, color, get in series:
            dots = [
                dict(time=t, value=100 * get(p, b))
                for t, (_, p, b) in sorted(data.items())
                if get(p, b) is not None
            ]
            if dots:
                payload["lines"].append(
                    dict(name=name, color=color, pane=pane, kind="line", data=dots)
                )
