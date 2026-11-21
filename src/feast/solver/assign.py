"""Pass 2: decide *which* chef does each step.

Pass 1 only guarantees that no more than ``len(chefs)`` people are needed at any moment.
Treating every attended block as an independent interval, that bound is exactly the
condition for a valid colouring of an interval graph, so an assignment always exists and chef
preferences and switching costs (which only steer this pass) can never make the problem
infeasible.

A step with two blocks (``start_end``: start it, come back to finish it) is *not* forced onto a
single chef - that would break the guarantee - but sticking with the same chef earns a bonus.

Objective, in the same cost units as the other weights (see ``Weights``):
  + chef preferences (``chef_preference`` per tick on a liked class)
  + continuity bonus for the same chef starting and finishing a step
  - context switches: each time a chef moves from one block to their next block of a different
    task type (``class``) or a different dish
  - ``chef_balance`` per tick of the busiest chef's attended time (even workload)
"""

from __future__ import annotations

from dataclasses import replace

from ortools.sat.python import cp_model

from feast.schedule import Placement, Schedule
from feast.spec.schema import Problem

SCALE = 10  # cost units -> integers
CONTINUITY_BONUS = 3  # cost units


def assign_chefs(problem: Problem, schedule: Schedule, *, time_limit: float = 10.0) -> Schedule:
    chefs = problem.kitchen.chefs
    n = len(chefs)
    w = problem.weights
    # One job per attended block: (placement index, block number, start, end), in time order.
    jobs = sorted(
        (
            (i, k, s, e)
            for i, p in enumerate(schedule.placements)
            for k, (s, e) in enumerate(p.chef_blocks(schedule.tick))
        ),
        key=lambda j: (j[2], j[3], j[0], j[1]),
    )
    if not jobs:
        return schedule

    m = cp_model.CpModel()
    y = {(j, c): m.NewBoolVar(f"y{j}.{c}") for j in range(len(jobs)) for c in range(n)}
    per_chef: list[list[cp_model.IntervalVar]] = [[] for _ in chefs]
    gain: list[cp_model.LinearExpr] = []
    cost: list[cp_model.LinearExpr] = []
    load: list[cp_model.LinearExpr] = [0] * n  # type: ignore[list-item]
    for j, (i, _, s, e) in enumerate(jobs):
        m.AddExactlyOne(y[j, c] for c in range(n))
        cls = schedule.placements[i].step_class
        ticks = (e - s) // schedule.tick
        for c, chef in enumerate(chefs):
            per_chef[c].append(m.NewOptionalIntervalVar(s, e - s, e, y[j, c], f"iv{j}.{c}"))
            pref = chef.preferences.get(cls, 0.0) * w.chef_preference
            gain.append(round(pref * SCALE) * ticks * y[j, c])
            load[c] = load[c] + ticks * y[j, c]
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
                gain.append(CONTINUITY_BONUS * SCALE * same)

    # Context switches: for chef c, blocks a < b (in time) are *consecutive* for c when both are
    # theirs and none of the blocks between is. (Lower bound suffices: we minimise the cost.)
    for a in range(len(jobs)):
        pa = schedule.placements[jobs[a][0]]
        for b in range(a + 1, len(jobs)):
            pb = schedule.placements[jobs[b][0]]
            price = round(
                SCALE
                * (
                    w.chef_switch_class * (pa.step_class != pb.step_class)
                    + w.chef_switch_dish * (pa.dish != pb.dish)
                )
            )
            if not price or jobs[b][2] < jobs[a][3]:  # free, or overlapping (never one chef)
                continue
            for c in range(n):
                consecutive = m.NewBoolVar(f"adj{a}.{b}.{c}")
                between = sum(y[k, c] for k in range(a + 1, b))
                m.Add(consecutive >= y[a, c] + y[b, c] - 1 - between)
                cost.append(price * consecutive)

    busiest = m.NewIntVar(0, sum((e - s) // schedule.tick for _, _, s, e in jobs), "busiest")
    for c in range(n):
        m.Add(busiest >= load[c])
    m.Maximize(sum(gain) - sum(cost) - round(w.chef_balance * SCALE) * busiest)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit
    solver.parameters.num_workers = 8
    solver.parameters.random_seed = 0
    status = solver.Solve(m)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):  # pragma: no cover - cannot happen
        raise RuntimeError("chef assignment failed despite a valid pass-1 schedule")

    by_step: dict[int, dict[int, str]] = {}
    for j, (i, k, _, _) in enumerate(jobs):
        by_step.setdefault(i, {})[k] = next(
            chefs[c].name for c in range(n) if solver.Value(y[j, c])
        )
    placements: list[Placement] = []
    for i, p in enumerate(schedule.placements):
        names = tuple(by_step[i][k] for k in sorted(by_step[i])) if i in by_step else ()
        # "Main" chef = whoever starts the step (they also finish it, unless the solver swapped).
        placements.append(replace(p, chef=names[0] if names else None, block_chefs=names))
    return replace(schedule, placements=placements)
