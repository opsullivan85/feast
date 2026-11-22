"""The oven's dial: one shared temperature per tick.

* every step running in the oven needs the dial inside its window, once its settle period (the
  first few minutes, while the oven may still be climbing or falling) is over;
* the dial moves like a real oven heading for a setpoint: at the full ramp rate (up / down),
  with at most one partial step as it lands, then holds for at least ``min_hold`` minutes (no
  instantaneous peaks or dips). It never glides slowly. It starts from ambient;
* movement is penalised (total degrees moved, direction reversals, and each separate
  adjustment), which gives the "mostly rising / mostly falling" profile that suits a slow gas
  oven, with a few long moves instead of many small ones.

The dial value of tick t applies to the whole tick; ticks spent ramping are therefore ticks in
which steps whose window is not yet reached cannot be running.
"""

from __future__ import annotations

from ortools.sat.python import cp_model

from feast.solver.context import Ctx
from feast.spec.schema import Problem, Step


def settle_minutes(problem: Problem, spec: Step) -> int:
    oven = problem.kitchen.oven
    if spec.oven is None or oven is None:
        return 0
    return spec.oven.settle if spec.oven.settle is not None else oven.settle


def add_oven_temperature(ctx: Ctx) -> None:
    oven = ctx.problem.kitchen.oven
    users = [sv for sv in ctx.steps.values() if sv.spec.oven]
    if oven is None or not users:
        return
    m, g, w = ctx.model, ctx.grid, ctx.problem.weights
    n = g.n_ticks
    amb = 5 * round(oven.ambient / 5)
    domain = cp_model.Domain.FromValues(list(range(amb, oven.temp_range[1] + 1, 5)))
    temps = [m.NewIntVarFromDomain(domain, f"T{t}") for t in range(n)]
    ctx.oven_temps = temps
    up, down = int(oven.ramp.up * g.tick), int(oven.ramp.down * g.tick)

    # Steps pin the dial while they run, after their settle period (but always for their last
    # tick, so a short step still cooks at its temperature).
    for sv in users:
        lo, hi = sv.spec.oven.temp  # type: ignore[union-attr]
        settle = -(-settle_minutes(ctx.problem, sv.spec) // g.tick)  # ticks, rounded up
        first = m.NewIntVar(0, n + settle, f"{sv.name}.first")
        m.AddMinEquality(first, [sv.start + settle, sv.end - 1])
        for t in range(n):
            settled = m.NewBoolVar(f"{sv.name}.se{t}")
            not_ended = m.NewBoolVar(f"{sv.name}.ne{t}")
            m.Add(first <= t).OnlyEnforceIf(settled)
            m.Add(first > t).OnlyEnforceIf(settled.Not())
            m.Add(sv.end > t).OnlyEnforceIf(not_ended)
            m.Add(sv.end <= t).OnlyEnforceIf(not_ended.Not())
            running = [settled, not_ended, sv.present]
            m.Add(temps[t] >= lo).OnlyEnforceIf(running)
            m.Add(temps[t] <= hi).OnlyEnforceIf(running)

    # Ramp limits, movement cost, reversal cost.
    moves: list[cp_model.IntVar] = []
    reversals: list[cp_model.IntVar] = []
    prev_moving: cp_model.IntVar | None = None
    prev_full_up = prev_full_down = None
    prev: cp_model.LinearExprT = amb
    last_up: cp_model.LinearExprT = 0  # 1 if the last non-zero move was upward
    last_down: cp_model.LinearExprT = 0
    for t in range(n):
        delta = temps[t] - prev
        m.Add(delta <= up)
        m.Add(delta >= -down)
        mag = m.NewIntVar(0, max(up, down), f"mag{t}")
        m.AddAbsEquality(mag, delta)
        ctx.add_cost("temp_variation", w.temp_variation, mag)

        # a new adjustment starts when the dial moves after a still tick (the first tick from
        # ambient counts too: warming the oven up is one adjustment)
        moving = m.NewBoolVar(f"mv{t}")
        m.Add(delta != 0).OnlyEnforceIf(moving)
        m.Add(delta == 0).OnlyEnforceIf(moving.Not())
        begins = m.NewBoolVar(f"mvstart{t}")
        if prev_moving is None:
            m.Add(begins == moving)
        else:
            m.Add(begins >= moving - prev_moving)
        ctx.add_cost("temp_change", w.temp_change, begins)
        # full-rate moves only: a partial step (the landing) must be followed by a hold
        full_up, full_down = m.NewBoolVar(f"fu{t}"), m.NewBoolVar(f"fd{t}")
        m.Add(delta == up).OnlyEnforceIf(full_up)
        m.Add(delta != up).OnlyEnforceIf(full_up.Not())
        m.Add(delta == -down).OnlyEnforceIf(full_down)
        m.Add(delta != -down).OnlyEnforceIf(full_down.Not())
        if prev_moving is not None:
            # previous tick moved partially (not full rate) => this tick must not move
            m.AddBoolOr([prev_moving.Not(), prev_full_up, prev_full_down, moving.Not()])
        prev_moving, prev_full_up, prev_full_down = moving, full_up, full_down
        moves.append(moving)

        rising, falling = m.NewBoolVar(f"rise{t}"), m.NewBoolVar(f"fall{t}")
        m.Add(delta > 0).OnlyEnforceIf(rising)
        m.Add(delta <= 0).OnlyEnforceIf(rising.Not())
        m.Add(delta < 0).OnlyEnforceIf(falling)
        m.Add(delta >= 0).OnlyEnforceIf(falling.Not())
        reversal = m.NewBoolVar(f"rev{t}")
        m.Add(reversal >= rising + last_down - 1)
        m.Add(reversal >= falling + last_up - 1)
        ctx.add_cost("temp_reversal", w.temp_reversal, reversal)
        reversals.append(reversal)

        new_up, new_down = m.NewBoolVar(f"lu{t}"), m.NewBoolVar(f"ld{t}")
        m.Add(new_up == 1).OnlyEnforceIf(rising)
        m.Add(new_down == 0).OnlyEnforceIf(rising)
        m.Add(new_down == 1).OnlyEnforceIf(falling)
        m.Add(new_up == 0).OnlyEnforceIf(falling)
        steady = [rising.Not(), falling.Not()]
        m.Add(new_up == last_up).OnlyEnforceIf(steady)
        m.Add(new_down == last_down).OnlyEnforceIf(steady)
        prev, last_up, last_down = temps[t], new_up, new_down

        hot = m.NewBoolVar(f"hot{t}")
        m.Add(temps[t] <= amb).OnlyEnforceIf(hot.Not())
        ctx.oven_hot.append(hot)

    # Minimum dwell: when a move ends (moving, then still), the dial holds for min_hold minutes.
    hold = -(-oven.min_hold // g.tick)
    for t in range(n - 1):
        for k in range(2, hold + 1):
            if t + k < n:
                m.Add(moves[t + k] <= 1 - moves[t] + moves[t + 1])
    # ...and a change of direction needs that hold too: no peak or dip without a plateau, so
    # an up-move cannot flip straight into a down-move.
    for t in range(n):
        for k in range(1, hold + 1):
            if t - k >= 0:
                m.Add(moves[t - k] <= 1 - reversals[t])
