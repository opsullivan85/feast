"""Pass 2: decide *which* chef does each step.

Pass 1 only guarantees that no more than ``len(chefs)`` people are needed at any moment.
Treating every attended block as an independent interval, that bound is exactly the
condition for a valid colouring of an interval graph, so an assignment always exists and chef
preferences (which only steer this pass) can never make the problem infeasible.

A step with two blocks (``start_end``: start it, come back to finish it) is *not* forced onto a
single chef - that would break the guarantee - but sticking with the same chef earns a bonus.

Objective: maximise preference-weighted attended minutes, then continuity, then balance load.
"""

from __future__ import annotations

from dataclasses import replace

from ortools.sat.python import cp_model

from feast.schedule import Placement, Schedule
from feast.spec.schema import Problem

PREF_SCALE = 1000  # preferences dominate everything else
CONTINUITY_BONUS = 400  # worth less than one minute of a unit preference


def assign_chefs(problem: Problem, schedule: Schedule, *, time_limit: float = 10.0) -> Schedule:
    chefs = problem.kitchen.chefs
    n = len(chefs)
    # One job per attended block: (placement index, block number, start, end)
    jobs = [
        (i, k, s, e)
        for i, p in enumerate(schedule.placements)
        for k, (s, e) in enumerate(p.chef_blocks(schedule.tick))
    ]
    if not jobs:
        return schedule

    m = cp_model.CpModel()
    y = {(j, c): m.NewBoolVar(f"y{j}.{c}") for j in range(len(jobs)) for c in range(n)}
    per_chef: list[list[cp_model.IntervalVar]] = [[] for _ in chefs]
    score: list[cp_model.LinearExpr] = []
    load: list[cp_model.LinearExpr] = [0] * n  # type: ignore[list-item]
    for j, (i, _, s, e) in enumerate(jobs):
        m.AddExactlyOne(y[j, c] for c in range(n))
        cls = schedule.placements[i].step_class
        for c, chef in enumerate(chefs):
            per_chef[c].append(m.NewOptionalIntervalVar(s, e - s, e, y[j, c], f"iv{j}.{c}"))
            score.append(round(chef.preferences.get(cls, 0.0) * PREF_SCALE) * (e - s) * y[j, c])
            load[c] = load[c] + (e - s) * y[j, c]
    for ivs in per_chef:
        m.AddNoOverlap(ivs)

    # Continuity: the same chef both starts and finishes a start_end step.
    first_job: dict[int, int] = {}
    for j, (i, k, _, _) in enumerate(jobs):
        if k == 0:
            first_job[i] = j
        else:
            for c in range(n):
                same = m.NewBoolVar(f"same{j}.{c}")
                m.AddImplication(same, y[first_job[i], c])
                m.AddImplication(same, y[j, c])
                score.append(CONTINUITY_BONUS * same)

    busiest = m.NewIntVar(0, sum(e - s for _, _, s, e in jobs), "busiest")
    for c in range(n):
        m.Add(busiest >= load[c])
    m.Maximize(sum(score) - busiest)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit
    solver.parameters.num_workers = 8
    status = solver.Solve(m)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):  # pragma: no cover - cannot happen
        raise RuntimeError("chef assignment failed despite a valid pass-1 schedule")

    # Report the chef who spends the most time on the step (the head chef, on ties).
    minutes: dict[int, dict[str, int]] = {}
    for j, (i, _, s, e) in enumerate(jobs):
        name = next(chefs[c].name for c in range(n) if solver.Value(y[j, c]))
        minutes.setdefault(i, {}).setdefault(name, 0)
        minutes[i][name] += e - s
    placements: list[Placement] = []
    for i, p in enumerate(schedule.placements):
        owner = max(minutes[i], key=lambda c: minutes[i][c]) if i in minutes else None
        placements.append(
            replace(p, chef=owner, helpers=tuple(sorted(set(minutes.get(i, {})) - {owner})))
        )
    return replace(schedule, placements=placements)
