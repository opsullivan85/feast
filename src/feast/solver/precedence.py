"""Dependencies between steps of a dish, with optional lag windows."""

from __future__ import annotations

from feast.solver.context import Ctx


def add_precedence(ctx: Ctx) -> None:
    m = ctx.model
    for (dish, _), sv in ctx.steps.items():
        for e in sv.spec.after:
            pred = ctx.steps[(dish, e.step)]
            m.Add(sv.start >= pred.end + ctx.grid.lag_ticks(e.min_lag, up=True)).OnlyEnforceIf(
                sv.present
            )
            if e.max_lag is not None:
                max_lag = max(ctx.grid.lag_ticks(e.max_lag, up=False), 0)
                m.Add(sv.start <= pred.end + max_lag).OnlyEnforceIf(sv.present)
