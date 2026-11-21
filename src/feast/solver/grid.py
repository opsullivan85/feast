"""Discretisation of time into ticks (the CP-SAT variables are tick counts)."""

from __future__ import annotations

import math
from dataclasses import dataclass

from feast.spec.schema import Problem


@dataclass(frozen=True)
class Grid:
    tick: int  # minutes per tick
    origin: int  # minute-of-day of tick 0
    n_ticks: int  # horizon: serving happens at tick n_ticks

    @classmethod
    def of(cls, p: Problem) -> Grid:
        return cls(
            p.tick_minutes, p.earliest_start, (p.serve_at - p.earliest_start) // p.tick_minutes
        )

    def minute(self, t: int) -> int:
        return self.origin + t * self.tick

    def duration_ticks(self, lo: int, hi: int) -> tuple[int, int]:
        """Whole-tick duration range: lo rounded up, hi rounded down (never empty)."""
        a = max(1, math.ceil(lo / self.tick))
        b = max(a, math.floor(hi / self.tick))
        return a, b

    def lag_ticks(self, minutes: int, *, up: bool) -> int:
        return math.ceil(minutes / self.tick) if up else math.floor(minutes / self.tick)
