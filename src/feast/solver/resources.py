"""Capacity constraints: chefs, oven slots, burners and generic pools."""

from __future__ import annotations

from ortools.sat.python import cp_model

from feast.solver.context import ChefBlock, Ctx, StepVars
from feast.spec.schema import Attention


def add_resources(ctx: Ctx) -> None:
    _chefs(ctx)
    _oven_slots(ctx)
    _burners(ctx)
    _pools(ctx)


def _chefs(ctx: Ctx) -> None:
    """Capacity: never more chefs needed at once than the kitchen has. Also records the chef
    blocks so the joint planner (or the assignment pass) can decide who covers each."""
    m = ctx.model
    for sv in ctx.steps.values():
        att = sv.spec.chef
        if att is Attention.none:
            continue
        lo, hi = sv.size_range
        mid = (lo + hi) // 2
        if att is Attention.active:
            ctx.chef_blocks.append(
                ChefBlock(sv, "whole", sv.start, sv.size, sv.end, sv.present, sv.interval, mid)
            )
            continue
        # start_end: needed for the first tick and (if the step is longer than 1 tick) the last.
        head = m.NewOptionalFixedSizeIntervalVar(sv.start, 1, sv.present, f"{sv.name}.head")
        ctx.chef_blocks.append(
            ChefBlock(sv, "head", sv.start, 1, sv.start + 1, sv.present, head, 1)
        )
        if hi < 2:
            continue
        if lo >= 2:
            tail_present = sv.present
        else:
            big = m.NewBoolVar(f"{sv.name}.big")
            m.Add(sv.size >= 2).OnlyEnforceIf(big)
            m.Add(sv.size <= 1).OnlyEnforceIf(big.Not())
            tail_present = m.NewBoolVar(f"{sv.name}.tail")
            m.AddBoolAnd([sv.present, big]).OnlyEnforceIf(tail_present)
            m.AddBoolOr([sv.present.Not(), big.Not(), tail_present])
            m.AddImplication(tail_present, sv.present)
        tail = m.NewOptionalFixedSizeIntervalVar(sv.end - 1, 1, tail_present, f"{sv.name}.tail_iv")
        ctx.chef_blocks.append(ChefBlock(sv, "tail", sv.end - 1, 1, sv.end, tail_present, tail, 1))
    if ctx.chef_blocks:
        m.AddCumulative(
            [b.interval for b in ctx.chef_blocks],
            [1] * len(ctx.chef_blocks),
            len(ctx.problem.kitchen.chefs),
        )


def _oven_slots(ctx: Ctx) -> None:
    oven = ctx.problem.kitchen.oven
    users = [sv for sv in ctx.steps.values() if sv.spec.oven]
    if oven and users:
        ctx.model.AddCumulative(
            [sv.interval for sv in users],
            [sv.spec.oven.slots for sv in users if sv.spec.oven],
            oven.slots,
        )


def _burners(ctx: Ctx) -> None:
    m = ctx.model
    per_burner: dict[str, list[cp_model.IntervalVar]] = {
        b.name: [] for b in ctx.problem.kitchen.burners
    }
    for sv in ctx.steps.values():
        need = sv.spec.burner
        if need is None:
            continue
        lits = []
        for b in ctx.problem.kitchen.burners:
            if b.size.rank < need.rank:
                continue
            lit = m.NewBoolVar(f"{sv.name}.on.{b.name}")
            sv.burner_choice[b.name] = lit
            lits.append(lit)
            per_burner[b.name].append(
                m.NewOptionalIntervalVar(sv.start, sv.size, sv.end, lit, f"{sv.name}.{b.name}")
            )
        m.Add(sum(lits) == 1).OnlyEnforceIf(sv.present)
        m.Add(sum(lits) == 0).OnlyEnforceIf(sv.present.Not())
    for ivs in per_burner.values():
        if ivs:
            m.AddNoOverlap(ivs)


def _pools(ctx: Ctx) -> None:
    for pool, cap in ctx.problem.kitchen.pools.items():
        users: list[StepVars] = [sv for sv in ctx.steps.values() if pool in sv.spec.uses]
        if users:
            ctx.model.AddCumulative(
                [sv.interval for sv in users], [sv.spec.uses[pool] for sv in users], cap
            )
