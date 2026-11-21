"""Pass 3: place steps onto physical positions (which oven rack, which burner, ...).

Capacity constraints in pass 1 only count; this pass decides *where*. A valid placement always
exists (it is interval colouring), so this can never fail. Multi-slot steps (the ham) are
steered onto adjacent racks, softly.
"""

from __future__ import annotations

from dataclasses import replace

from ortools.sat.python import cp_model

from feast.schedule import Schedule
from feast.spec.schema import Problem


def assign_layout(problem: Problem, schedule: Schedule) -> Schedule:
    k = problem.kitchen
    lanes: dict[int, list[tuple[str, str]]] = {i: [] for i in range(len(schedule.placements))}
    layout: list[tuple[str, tuple[str, ...]]] = []

    if k.oven:
        names = tuple(f"rack {r + 1}" for r in range(k.oven.slots))
        layout.append(("Oven", names))
        items = [
            (i, p.start, p.end, p.oven_slots)
            for i, p in enumerate(schedule.placements)
            if p.oven_slots
        ]
        for i, units in _place(items, k.oven.slots, adjacent=True).items():
            lanes[i] += [("Oven", names[u]) for u in units]

    if k.burners:
        burner_names = tuple(
            b.name if b.name == b.size.value else f"{b.name} ({b.size.value})" for b in k.burners
        )
        layout.append(("Burners", burner_names))
        by_name = dict(zip((b.name for b in k.burners), burner_names, strict=True))
        for i, p in enumerate(schedule.placements):
            if p.burner:
                lanes[i].append(("Burners", by_name[p.burner]))

    for pool, cap in k.pools.items():
        names = (pool,) if cap == 1 else tuple(f"{pool} {u + 1}" for u in range(cap))
        layout.append((pool.replace("_", " ").title(), names))
        items = [
            (i, p.start, p.end, problem.dishes[p.dish].steps[p.step].uses[pool])
            for i, p in enumerate(schedule.placements)
            if pool in problem.dishes[p.dish].steps[p.step].uses
        ]
        for i, units in _place(items, cap, adjacent=False).items():
            lanes[i] += [(pool.replace("_", " ").title(), names[u]) for u in units]

    placements = [replace(p, lanes=tuple(lanes[i])) for i, p in enumerate(schedule.placements)]
    return replace(schedule, placements=placements, layout=tuple(layout))


def _place(
    items: list[tuple[int, int, int, int]], capacity: int, *, adjacent: bool
) -> dict[int, tuple[int, ...]]:
    """items = (key, start, end, demand). Returns key -> unit indices."""
    if not items:
        return {}
    m = cp_model.CpModel()
    x = {(i, u): m.NewBoolVar(f"x{i}.{u}") for i, *_ in items for u in range(capacity)}
    per_unit: list[list[cp_model.IntervalVar]] = [[] for _ in range(capacity)]
    gaps = []
    for i, s, e, demand in items:
        m.Add(sum(x[i, u] for u in range(capacity)) == demand)
        for u in range(capacity):
            per_unit[u].append(m.NewOptionalIntervalVar(s, e - s, e, x[i, u], f"iv{i}.{u}"))
        if adjacent and demand > 1:
            lo = m.NewIntVar(0, capacity - 1, f"lo{i}")
            hi = m.NewIntVar(0, capacity - 1, f"hi{i}")
            for u in range(capacity):
                m.Add(lo <= u).OnlyEnforceIf(x[i, u])
                m.Add(hi >= u).OnlyEnforceIf(x[i, u])
            gaps.append(hi - lo + 1 - demand)
    for ivs in per_unit:
        m.AddNoOverlap(ivs)
    if gaps:
        m.Minimize(sum(gaps))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 5
    status = solver.Solve(m)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):  # pragma: no cover - cannot happen
        raise RuntimeError("layout failed despite a valid pass-1 schedule")
    return {i: tuple(u for u in range(capacity) if solver.Value(x[i, u])) for i, *_ in items}
