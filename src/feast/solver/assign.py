"""Pass 2: decide *which* chef does each step.

Pass 1 only guarantees that no more than ``len(chefs)`` people are needed at any moment.
Because that is an interval-overlap bound, a valid assignment always exists, so chef
preferences (which only steer this pass) can never make the problem infeasible.
Objective: maximise preference-weighted attended minutes, then balance workload.
"""

from __future__ import annotations

from dataclasses import replace

from ortools.sat.python import cp_model

from feast.schedule import Placement, Schedule
from feast.spec.schema import Problem

PREF_SCALE = 1000  # preferences dominate load balancing


def assign_chefs(problem: Problem, schedule: Schedule, *, time_limit: float = 10.0) -> Schedule:
    chefs = problem.kitchen.chefs
    jobs = [(i, p, p.chef_blocks(schedule.tick)) for i, p in enumerate(schedule.placements)]
    jobs = [(i, p, b) for i, p, b in jobs if b]
    if not jobs:
        return schedule

    m = cp_model.CpModel()
    y = {(i, c): m.NewBoolVar(f"y{i}.{c}") for i, _, _ in jobs for c in range(len(chefs))}
    per_chef: list[list[cp_model.IntervalVar]] = [[] for _ in chefs]
    score: list[cp_model.LinearExpr] = []
    load = [0] * len(chefs)
    for i, p, blocks in jobs:
        m.AddExactlyOne(y[i, c] for c in range(len(chefs)))
        minutes = sum(e - s for s, e in blocks)
        for c, chef in enumerate(chefs):
            for k, (s, e) in enumerate(blocks):
                per_chef[c].append(m.NewOptionalIntervalVar(s, e - s, e, y[i, c], f"iv{i}.{c}.{k}"))
            pref = chef.preferences.get(p.step_class, 0.0)
            score.append(round(pref * PREF_SCALE) * minutes * y[i, c])
            load[c] = load[c] + minutes * y[i, c]
    for ivs in per_chef:
        m.AddNoOverlap(ivs)
    busiest = m.NewIntVar(0, sum(sum(e - s for s, e in b) for _, _, b in jobs), "busiest")
    for c in range(len(chefs)):
        m.Add(busiest >= load[c])
    m.Maximize(sum(score) - busiest)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit
    solver.parameters.num_workers = 8
    status = solver.Solve(m)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):  # pragma: no cover - cannot happen
        raise RuntimeError("chef assignment failed despite a valid pass-1 schedule")

    chef_of: dict[int, str] = {
        i: chefs[next(c for c in range(len(chefs)) if solver.Value(y[i, c]))].name
        for i, _, _ in jobs
    }
    placements: list[Placement] = [
        replace(p, chef=chef_of.get(i)) for i, p in enumerate(schedule.placements)
    ]
    return replace(schedule, placements=placements)
