"""Small local stage journal. No telemetry failure may suppress a forecast."""

from contextlib import contextmanager
from contextvars import ContextVar
from time import perf_counter
from .live import atomic_json
from .providers.base_provider import now

STAGES = (
    "Market data received",
    "Provider validation",
    "Price normalization",
    "Technical indicators",
    "Chart patterns",
    "Options features",
    "Market correlations",
    "Market regime",
    "ML inference",
    "Probability calibration",
    "Signal eligibility",
    "Risk checks",
    "Simulated decision",
    "Forecast saved",
    "Dashboard updated",
)
_active = ContextVar("execution_cycle", default=None)


def _save():
    state = _active.get()
    if state and state[0]:
        try:
            atomic_json(state[0], state[1])
        except OSError:
            state[0] = None


@contextmanager
def cycle(root=None, kind="scheduler"):
    t = now()
    record = dict(start=t.isoformat(), kind=kind, status="RUNNING", stages={})
    path = (
        root
        / "operations"
        / "cycles"
        / t.strftime("%Y-%m-%d")
        / (str(t.value) + ".json")
        if root
        else None
    )
    token = _active.set([path, record])
    try:
        _save()
        yield record
        record["status"] = "COMPLETED"
    except Exception as e:
        record.update(status="FAILED", error=type(e).__name__)
        raise
    finally:
        record.update(end=now().isoformat())
        _save()
        _active.reset(token)


@contextmanager
def stage(number, source, count=None):
    state = _active.get()
    if state is None:
        yield {}
        return
    item = dict(start=now().isoformat(), source=source, count=count, status="RUNNING")
    state[1]["stages"][STAGES[number - 1]] = item
    _save()
    start = perf_counter()
    try:
        yield item
        item["status"] = "COMPLETED"
    except Exception as e:
        item.update(status="FAILED", error=type(e).__name__)
        raise
    finally:
        item.update(
            end=now().isoformat(),
            milliseconds=round(1000 * (perf_counter() - start), 3),
        )
        _save()


def stage_table(record):
    out = []
    for number, name in enumerate(STAGES, 1):
        row = record.get("stages", {}).get(name)
        if row is None:
            status = "WAITING" if record.get("status") == "RUNNING" else "SKIPPED"
            reason = {
                4: "Computed in chart or bundled daily features",
                5: "Computed in chart or bundled daily features",
                6: "Separate research page",
                7: "Separate research page",
                8: "Daily model only",
                10: "No separate calibrator",
                15: "Browser session only",
            }.get(number, "Not scheduled, already saved or prior stage unavailable")
            if not record:
                status, reason = "UNAVAILABLE", "No recorded cycle"
            row = dict(status=status, reason=reason)
        out.append({"Stage": name, **row})
    return out
