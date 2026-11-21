"""Solver output. Pure data: nothing here knows about CP-SAT or matplotlib."""

from __future__ import annotations

from dataclasses import dataclass, field

from feast.spec.schema import Attention


def fmt_clock(minutes: int) -> str:
    """Minutes after midnight -> '7:05 PM'."""
    h, m = divmod(minutes, 60)
    return f"{(h - 1) % 12 + 1}:{m:02d} {'AM' if h % 24 < 12 else 'PM'}"


@dataclass(frozen=True)
class Placement:
    dish: str
    step: str
    step_class: str
    start: int  # minutes after midnight
    end: int
    attention: Attention
    heat: bool
    chef: str | None = None  # main chef
    helpers: tuple[str, ...] = ()  # anyone else who covers part of a start_end step
    burner: str | None = None
    oven_slots: int = 0
    oven_temp_range: tuple[int, int] | None = None  # what the step tolerates

    @property
    def duration(self) -> int:
        return self.end - self.start

    @property
    def label(self) -> str:
        return f"{self.dish}: {self.step}"

    def chef_blocks(self, tick: int) -> list[tuple[int, int]]:
        """Time spans in which a chef is physically tied up by this step."""
        if self.attention is Attention.none:
            return []
        if self.attention is Attention.active:
            return [(self.start, self.end)]
        if self.duration < 2 * tick:  # start_end on a one-tick step: just the one tick
            return [(self.start, self.start + tick)]
        return [(self.start, self.start + tick), (self.end - tick, self.end)]


@dataclass(frozen=True)
class Schedule:
    name: str
    earliest_start: int
    serve_at: int
    tick: int
    placements: list[Placement]
    # (minute, dial temperature in F) at the *start* of each tick, plus a final point at serve.
    oven_trajectory: list[tuple[int, int]] = field(default_factory=list)
    skipped_optional: list[str] = field(default_factory=list)  # "dish: step"
    status: str = "OPTIMAL"
    objective: dict[str, float] = field(default_factory=dict)  # cost breakdown

    def by_dish(self, dish: str) -> list[Placement]:
        return sorted((p for p in self.placements if p.dish == dish), key=lambda p: p.start)

    def chefs(self) -> list[str]:
        return sorted({p.chef for p in self.placements if p.chef})
