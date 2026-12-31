"""Read-only Streamlit bridge for the locally bundled Lightweight Charts UI."""

from bisect import bisect_left
from math import ceil, isfinite
from pathlib import Path


def _epoch(value) -> int:
    if not isinstance(value, (int, float)) or not 0 < value < 10_000_000_000:
        raise ValueError("Expected a UTC timestamp in epoch seconds")
    return ceil(value)


def _validate_times(rows) -> list[int]:
    times = [_epoch(row["time"]) for row in rows]
    if any(a >= b for a, b in zip(times, times[1:])):
        raise ValueError("Chart timestamps must be unique and strictly increasing")
    if any(row["time"] != t for row, t in zip(rows, times)):
        raise ValueError("Series require integer epoch seconds")
    return times


def prepare(payload: dict) -> dict:
    """Resolve availability against visible bar ends without mutating history.

    The caller owns filtering by replay cutoff. A new event beyond the last
    candle receives its own time slot without a fabricated price or volume.
    """
    bars = payload["candles"]
    times = _validate_times(bars)
    for bar in bars:
        o, h, low, c = (bar[field] for field in ("open", "high", "low", "close"))
        if not all(map(isfinite, (o, h, low, c))) or not (
            low <= min(o, c) <= max(o, c) <= h
        ):
            raise ValueError("Invalid chart OHLC")
        v = bar.get("volume")
        if v is not None and (not isfinite(v) or v < 0):
            raise ValueError("Invalid chart volume")
    for line in payload.get("lines", []):
        _validate_times(line["data"])
        if any(
            row.get("value") is not None and not isfinite(row["value"])
            for row in line["data"]
        ):
            raise ValueError("Use whitespace for missing series values")
    events = []
    for event in payload.get("events", []):
        stamp = _epoch(event["time"])
        i = bisect_left(times, stamp)
        if times:
            events.append(
                dict(
                    event,
                    id=str(event["id"]),
                    anchor=times[i] if i < len(times) else stamp,
                )
            )
    return dict(payload, events=sorted(events, key=lambda e: e["time"]))


def render(payload: dict, key: str = "research_chart") -> str | None:
    """Return the selected event ID only while it belongs to this visible view."""
    from streamlit.components.v1 import declare_component

    view = prepare(payload)
    component = declare_component("chart", path=Path(__file__).with_name("tv_frontend"))
    selected = component(payload=view, key=key, default=None)
    if isinstance(selected, str) and any(e["id"] == selected for e in view["events"]):
        return selected
    return None
