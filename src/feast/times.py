"""Friendly time input: "18:00", "6pm", "6:30 pm", "now", and "+4h" (relative to the start)."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from feast.spec.errors import ProblemError

ASAP = "asap"
ASAP_HORIZON = 14 * 60  # minutes of horizon searched when the finish time is "as soon as possible"
_CLOCK = re.compile(r"^(\d{1,2})(?::(\d{2}))?\s*(am|pm|a|p)?$", re.I)
_REL = re.compile(
    r"^\+\s*(?:(\d+(?:\.\d+)?)\s*h(?:ours?|rs?)?)?\s*(?:(\d+)\s*m(?:in(?:ute)?s?)?)?$", re.I
)


def parse_clock(value: Any, *, tick: int = 5, now: datetime | None = None) -> int:
    """Minutes after midnight. ``now`` is the current time rounded up to the tick."""
    if isinstance(value, int | float) and not isinstance(value, bool):
        return int(value)
    text = str(value).strip().lower()
    if text == "now":
        t = now or datetime.now()
        minutes = t.hour * 60 + t.minute + (1 if t.second else 0)
        return -(-minutes // tick) * tick
    m = _CLOCK.match(text)
    if not m:
        raise ProblemError(f"can't read the time '{value}': try 18:00, 6pm, 6:30pm or now")
    hour, minute, ampm = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
    if ampm:
        if not 1 <= hour <= 12:
            raise ProblemError(f"can't read the time '{value}'")
        hour = hour % 12 + (12 if ampm.startswith("p") else 0)
    if hour > 47 or minute > 59:  # past midnight (24:30) is allowed for late dinners
        raise ProblemError(f"can't read the time '{value}'")
    return hour * 60 + minute


def parse_relative(value: str) -> int | None:
    """'+4h', '+90m', '+2h30m' -> minutes, or None if it isn't relative."""
    text = str(value).strip().lower()
    if not text.startswith("+"):
        return None
    m = _REL.match(text)
    if not m or not (m.group(1) or m.group(2)):
        raise ProblemError(f"can't read the duration '{value}': try +4h, +90m or +2h30m")
    return round(float(m.group(1) or 0) * 60) + int(m.group(2) or 0)


def resolve_times(data: dict[str, Any], *, now: datetime | None = None) -> dict[str, Any]:
    """Turn friendly ``earliest_start`` / ``serve_at`` values into minutes.

    ``serve_at: asap`` (the solver finds the earliest finish) sets ``asap: true`` and a
    provisional far-off serve time; ``serve_at: +4h`` is relative to the start."""
    out = dict(data)
    tick = int(out.get("tick_minutes", 5))
    if "earliest_start" in out:
        out["earliest_start"] = parse_clock(out["earliest_start"], tick=tick, now=now)
    start = out.get("earliest_start")
    serve = out.get("serve_at")
    if isinstance(serve, str) and serve.strip().lower() == ASAP:
        if start is None:
            raise ProblemError("serve_at: asap needs an earliest_start")
        out["asap"] = True
        out["serve_at"] = start + ASAP_HORIZON
    elif isinstance(serve, str) and (rel := parse_relative(serve)) is not None:
        if start is None:
            raise ProblemError(f"serve_at: {serve} needs an earliest_start")
        out["serve_at"] = start + -(-rel // tick) * tick
    elif serve is not None:
        out["serve_at"] = parse_clock(serve, tick=tick, now=now)
    return out
