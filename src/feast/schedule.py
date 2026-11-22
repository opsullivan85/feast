"""Solver output. Pure data: nothing here knows about CP-SAT or matplotlib."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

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
    # Who covers each attended block, aligned with chef_blocks() (a start_end step has two).
    block_chefs: tuple[str, ...] = ()
    # Physical places occupied while running: (group, lane), e.g. ("Oven", "rack 2").
    lanes: tuple[tuple[str, str], ...] = ()
    burner: str | None = None
    oven_slots: int = 0
    oven_temp_range: tuple[int, int] | None = None  # what the step tolerates
    oven_settle: int = 0  # minutes at the start during which the dial may be outside it

    @property
    def duration(self) -> int:
        return self.end - self.start

    def staffed_blocks(self, tick: int) -> list[tuple[int, int, str]]:
        """(start, end, chef) for each block a chef is tied up."""
        return [
            (s, e, c) for (s, e), c in zip(self.chef_blocks(tick), self.block_chefs, strict=True)
        ]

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
    # Resource layout for display: (group, lanes) e.g. ("Oven", ("rack 1", "rack 2", ...)).
    layout: tuple[tuple[str, tuple[str, ...]], ...] = ()
    status: str = "OPTIMAL"
    notes: list[str] = field(default_factory=list)
    objective: dict[str, float] = field(default_factory=dict)  # cost breakdown

    def dial_during(self, start: int, end: int) -> tuple[int, int] | None:
        """(min, max) oven dial reading over [start, end), or None without an oven."""
        temps = [t for m, t in self.oven_trajectory if start <= m < end]
        return (min(temps), max(temps)) if temps else None

    def chef_sequence(self, chef: str) -> list[tuple[int, int, Placement]]:
        """(start, end, placement) for every block a chef covers, in time order."""
        blocks = [
            (s, e, p)
            for p in self.placements
            for s, e, c in p.staffed_blocks(self.tick)
            if c == chef
        ]
        return sorted(blocks, key=lambda b: (b[0], b[1]))

    def chef_switches(self) -> dict[str, dict[str, int]]:
        """Per chef: changes of task type (class) and of dish between consecutive blocks."""
        out: dict[str, dict[str, int]] = {}
        for chef in self.chefs():
            seq = [p for _, _, p in self.chef_sequence(chef)]
            out[chef] = {
                "class": sum(
                    a.step_class != b.step_class for a, b in zip(seq, seq[1:], strict=False)
                ),
                "dish": sum(a.dish != b.dish for a, b in zip(seq, seq[1:], strict=False)),
            }
        return out

    def by_dish(self, dish: str) -> list[Placement]:
        return sorted((p for p in self.placements if p.dish == dish), key=lambda p: p.start)

    def chefs(self) -> list[str]:
        return sorted({c for p in self.placements for c in p.block_chefs})

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2, default=str)
