"""Soft objectives. Each term is registered on the context under a named component so
the cost breakdown can be reported."""

from __future__ import annotations

from feast.solver.context import Ctx


def add_objective_terms(ctx: Ctx) -> None:
    _optional_steps(ctx)
    _duration_deviation(ctx)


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
