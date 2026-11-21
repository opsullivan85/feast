"""Soft objectives. Each term is registered on the context under a named component so
the cost breakdown can be reported."""

from __future__ import annotations

from feast.solver.context import Ctx


def add_objective_terms(ctx: Ctx) -> None:
    _optional_steps(ctx)
    _duration_deviation(ctx)
    _freshness_and_hot_hold(ctx)
    _span(ctx)


def _optional_steps(ctx: Ctx) -> None:
    for sv in ctx.steps.values():
        if sv.spec.optional:
            ctx.add_cost("optional_step", ctx.problem.weights.optional_step, sv.present)


def _duration_deviation(ctx: Ctx) -> None:
    """Prefer each step's nominal (midpoint) duration over the edges of its range."""
    m = ctx.model
    for sv in ctx.steps.values():
        lo, hi = sv.size_range
        if lo == hi:
            continue
        dev = m.NewIntVar(0, hi - lo, f"{sv.name}.dev")
        m.AddAbsEquality(dev, sv.size - (lo + hi) // 2)
        ctx.add_cost("duration_deviation", ctx.problem.weights.duration_deviation, dev)


def _freshness_and_hot_hold(ctx: Ctx) -> None:
    """Per dish: how long before serving was it last heated? Capped by ``hot_hold``."""
    m, n = ctx.model, ctx.grid.n_ticks
    for dn, dish in ctx.problem.dishes.items():
        heaters = [sv for (d, _), sv in ctx.steps.items() if d == dn and sv.spec.heats]
        if not heaters:
            continue
        last = m.NewIntVar(0, n, f"{dn}.last_heat")
        chosen = []
        for sv in heaters:
            m.Add(last >= sv.end).OnlyEnforceIf(sv.present)
            c = m.NewBoolVar(f"{dn}.{sv.name}.is_last")
            m.AddImplication(c, sv.present)
            m.Add(last == sv.end).OnlyEnforceIf(c)
            chosen.append(c)
        m.AddExactlyOne(chosen)
        if dish.hot_hold is not None:
            m.Add(n - last <= ctx.grid.lag_ticks(dish.hot_hold, up=False))
        gap = m.NewIntVar(0, n, f"{dn}.gap")
        m.Add(gap == n - last)
        ctx.add_cost("freshness", ctx.problem.weights.freshness, gap)


def _span(ctx: Ctx) -> None:
    """Start as late as possible: the first activity (a step, or the oven turning on)."""
    m, n = ctx.model, ctx.grid.n_ticks
    first = m.NewIntVar(0, n, "first_start")
    for sv in ctx.steps.values():
        m.Add(first <= sv.start).OnlyEnforceIf(sv.present)
    for t, hot in enumerate(ctx.oven_hot):
        m.Add(first <= t).OnlyEnforceIf(hot)
    gap = m.NewIntVar(0, n, "span")
    m.Add(gap == n - first)
    ctx.add_cost("span", ctx.problem.weights.span, gap)
