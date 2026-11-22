"""Quality metrics for a solved schedule, independent of how it was produced.

Used to judge whether the default objective weights give sensible results across many
different kitchens / chefs / meals (see ``scripts/calibrate_weights.py``).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from feast.schedule import Schedule
from feast.spec.schema import Problem
from feast.verify import verify


@dataclass(frozen=True)
class Metrics:
    n_chefs: int
    n_dishes: int
    n_steps: int  # scheduled (non-skipped) steps
    violations: list[str] = field(default_factory=list)  # from the independent verifier
    chef_minutes: dict[str, int] = field(default_factory=dict)
    # max chef workload / mean chef workload: 1.0 = perfectly even (None with a single chef)
    workload_skew: float | None = None
    idle_chefs: int = 0  # chefs doing < 25% of an even share (only meaningful with 2+ chefs)
    temp_reversals: int = 0  # up/down direction changes of the oven dial
    temp_travel: int = 0  # total degrees the dial moved
    temp_changes: int = 0  # separate dial adjustments (runs of consecutive moving ticks)
    reheats: int = 0
    reheat_options: int = 0
    max_hold_gap: int = 0  # worst minutes between a dish's last heating and serving
    class_switch_rate: float = 0.0  # class changes / consecutive-task pairs, all chefs
    dish_switch_rate: float = 0.0
    span_minutes: int = 0  # serving time minus first activity (incl. turning the oven on)

    @property
    def valid(self) -> bool:
        return not self.violations


def schedule_metrics(problem: Problem, s: Schedule) -> Metrics:
    chefs = problem.kitchen.chefs
    minutes = {c.name: sum(e - b for b, e, _ in s.chef_sequence(c.name)) for c in chefs}
    total = sum(minutes.values())
    skew = idle = None
    if len(chefs) >= 2 and total:
        mean = total / len(chefs)
        skew = max(minutes.values()) / mean
        idle = sum(1 for m in minutes.values() if m < 0.25 * mean)

    temps = [t for _, t in s.oven_trajectory]
    moves = [b - a for a, b in zip(temps, temps[1:], strict=False) if b != a]
    steps = [b - a for a, b in zip(temps, temps[1:], strict=False)]
    changes = sum(1 for i, d in enumerate(steps) if d and (i == 0 or not steps[i - 1]))
    reversals = sum(1 for a, b in zip(moves, moves[1:], strict=False) if a * b < 0)

    pairs = class_sw = dish_sw = 0
    for sw in s.chef_switches().values():
        class_sw += sw["class"]
        dish_sw += sw["dish"]
    for c in chefs:
        pairs += max(len(s.chef_sequence(c.name)) - 1, 0)

    gaps = []
    for dish in problem.dishes:
        ends = [p.end for p in s.by_dish(dish) if p.heat]
        if ends:
            gaps.append(s.serve_at - max(ends))
    options = sum(1 for d in problem.dishes.values() for st in d.steps.values() if st.optional)

    starts = [p.start for p in s.placements]
    if s.oven_trajectory:  # the oven turning on counts as the first activity
        base = s.oven_trajectory[0][1]
        starts += [m for m, t in s.oven_trajectory if t > base][:1]
    return Metrics(
        n_chefs=len(chefs),
        n_dishes=len(problem.dishes),
        n_steps=len(s.placements),
        violations=verify(problem, s),
        chef_minutes=minutes,
        workload_skew=skew,
        idle_chefs=idle or 0,
        temp_reversals=reversals,
        temp_travel=sum(abs(m) for m in moves),
        temp_changes=changes,
        reheats=options - len(s.skipped_optional),
        reheat_options=options,
        max_hold_gap=max(gaps, default=0),
        class_switch_rate=class_sw / pairs if pairs else 0.0,
        dish_switch_rate=dish_sw / pairs if pairs else 0.0,
        span_minutes=s.serve_at - min(starts) if starts else 0,
    )
