"""Orchestrates model building, solving and extraction of a :class:`Schedule`."""

from __future__ import annotations

from dataclasses import replace

from ortools.sat.python import cp_model

from feast.schedule import Placement, Schedule, fmt_clock
from feast.solver.asap import earliest_serve
from feast.solver.assign import assign_chefs
from feast.solver.chef_joint import add_chef_plan
from feast.solver.context import Ctx, build_step_vars
from feast.solver.grid import Grid
from feast.solver.layout import assign_layout
from feast.solver.objective import add_objective_terms
from feast.solver.oven import add_oven_temperature, settle_minutes
from feast.solver.precedence import add_precedence
from feast.solver.resources import add_resources
from feast.spec.schema import Problem


class Infeasible(RuntimeError):
    """No schedule satisfies the hard constraints."""


def solve(
    problem: Problem,
    *,
    time_limit: float = 30.0,
    workers: int = 8,
    seed: int = 0,
    assign: bool = True,
) -> Schedule:
    """Solve a problem. When the finish time is "as soon as possible" (``problem.asap``) the
    earliest feasible serve time is found first (see :mod:`feast.solver.asap`)."""
    if problem.asap:
        fixed = earliest_serve(problem, workers=workers, seed=seed)
        schedule = _solve_fixed(
            fixed, time_limit=time_limit, workers=workers, seed=seed, assign=assign
        )
        note = f"finish time chosen by the solver: earliest possible, {fmt_clock(fixed.serve_at)}"
        return replace(schedule, notes=[*schedule.notes, note])
    return _solve_fixed(problem, time_limit=time_limit, workers=workers, seed=seed, assign=assign)


def _solve_fixed(
    problem: Problem,
    *,
    time_limit: float,
    workers: int,
    seed: int,
    assign: bool,
) -> Schedule:
    """Pass 1 (timing, oven, burners, and - when ``chef_planning == "joint"`` - which chef),
    pass 2 (which chef, for ``"after"``), pass 3 (which rack/burner)."""
    joint = problem.chef_planning == "joint"
    grid = Grid.of(problem)
    model = cp_model.CpModel()
    ctx = Ctx(problem, grid, model, build_step_vars(problem, grid, model))
    add_precedence(ctx)
    add_resources(ctx)
    add_oven_temperature(ctx)  # before objectives: they use its 'oven on' literals
    add_objective_terms(ctx)
    if joint:
        add_chef_plan(ctx)
    model.Minimize(sum(sum(terms) for terms in ctx.costs.values()))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit
    solver.parameters.num_workers = workers
    solver.parameters.random_seed = seed
    status = solver.Solve(model)
    if status == cp_model.UNKNOWN and joint:
        # The richer joint model found nothing in time: fall back to the cheaper two-step plan.
        fallback = problem.model_copy(update={"chef_planning": "after"})
        result = _solve_fixed(
            fallback, time_limit=time_limit, workers=workers, seed=seed, assign=assign
        )
        note = "joint chef planning timed out; chefs were assigned after timing"
        return replace(result, notes=[*result.notes, note])
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise Infeasible(
            f"no feasible schedule ({solver.StatusName(status)}). Try an earlier earliest_start, "
            "wider temperature/duration ranges, more chefs, or fewer required steps."
        )
    schedule = _extract(ctx, solver, "OPTIMAL" if status == cp_model.OPTIMAL else "FEASIBLE")
    if not assign:
        return schedule
    if not joint:
        schedule = assign_chefs(problem, schedule)
    return assign_layout(problem, schedule)


def _extract(ctx: Ctx, solver: cp_model.CpSolver, status: str) -> Schedule:
    g = ctx.grid
    placements: list[Placement] = []
    skipped: list[str] = []
    for sv in ctx.steps.values():
        if not solver.Value(sv.present):
            skipped.append(f"{sv.dish}: {sv.name}")
            continue
        burner = next((b for b, lit in sv.burner_choice.items() if solver.Value(lit)), None)
        names = tuple(
            ctx.problem.kitchen.chefs[
                next(c for c, lit in blk.chef.items() if solver.Value(lit))
            ].name
            for blk in ctx.chef_blocks
            if blk.sv is sv and blk.chef and solver.Value(blk.present)
        )
        placements.append(
            Placement(
                dish=sv.dish,
                step=sv.name,
                step_class=sv.spec.step_class,
                start=g.minute(solver.Value(sv.start)),
                end=g.minute(solver.Value(sv.end)),
                attention=sv.spec.chef,
                heat=sv.spec.heats,
                burner=burner,
                chef=names[0] if names else None,
                block_chefs=names,
                oven_slots=sv.spec.oven.slots if sv.spec.oven else 0,
                oven_temp_range=sv.spec.oven.temp if sv.spec.oven else None,
                oven_settle=settle_minutes(ctx.problem, sv.spec),
            )
        )
    placements.sort(key=lambda p: (p.start, p.dish, p.step))
    breakdown = {
        name: sum(solver.Value(t) for t in terms) / ctx.COST_SCALE
        for name, terms in ctx.costs.items()
    }
    return Schedule(
        name=ctx.problem.name,
        earliest_start=ctx.problem.earliest_start,
        serve_at=ctx.problem.serve_at,
        tick=g.tick,
        placements=placements,
        oven_trajectory=_trajectory(ctx, solver),
        skipped_optional=skipped,
        status=status,
        objective=breakdown,
    )


def _trajectory(ctx: Ctx, solver: cp_model.CpSolver) -> list[tuple[int, int]]:
    """Dial value at the start of each tick (plus the last value held until serving)."""
    if not ctx.oven_temps:
        return []
    g = ctx.grid
    pts = [(g.minute(t), solver.Value(v)) for t, v in enumerate(ctx.oven_temps)]
    pts.append((g.minute(g.n_ticks), pts[-1][1]))
    return pts
