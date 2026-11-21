"""Joint planning: decide *who* does each block together with *when* it happens.

Every chef block gets a chef. Each chef then follows a single route through "their" blocks
(an ``AddCircuit`` with a depot = start/end of day), and each hop between consecutive blocks
costs something if the task type or the dish changes. Because timing is still being decided,
the solver can line same-type / same-dish work up for one person.

Soft terms (all in the usual cost units):
  - chef preferences by step class (reward),
  - context switches (task type, dish),
  - a small reward when the same chef starts *and* finishes a start_end step,
  - a tiny balance term on the busiest chef.
A valid assignment always exists whenever pass 1 is feasible (capacity ≤ number of chefs), so
none of this can make a problem infeasible.
"""

from __future__ import annotations

from ortools.sat.python import cp_model

from feast.solver.context import ChefBlock, Ctx

CONTINUITY_REWARD = 3.0


def add_chef_plan(ctx: Ctx) -> None:
    blocks = ctx.chef_blocks
    chefs = ctx.problem.kitchen.chefs
    if not blocks:
        return
    m, w = ctx.model, ctx.problem.weights
    n_chefs, n = len(chefs), len(blocks)
    ancestors = _ancestors(ctx)

    for b in blocks:
        b.chef = {c: m.NewBoolVar(f"chef.{b.sv.name}.{b.kind}.{c}") for c in range(n_chefs)}
        m.Add(sum(b.chef.values()) == 1).OnlyEnforceIf(b.present)
        m.Add(sum(b.chef.values()) == 0).OnlyEnforceIf(b.present.Not())

    loads = []
    for c, chef in enumerate(chefs):
        # one chef cannot be in two places at once
        m.AddNoOverlap(
            [
                m.NewOptionalIntervalVar(
                    b.start, b.size, b.end, b.chef[c], f"c{c}.{b.sv.name}.{b.kind}"
                )
                for b in blocks
            ]
        )
        _route(ctx, c, ancestors)
        for b in blocks:
            pref = chef.preferences.get(b.sv.spec.step_class, 0.0)
            ctx.add_cost("chef_preference", -pref * w.chef_preference * b.ticks, b.chef[c])
        loads.append(sum(b.ticks * b.chef[c] for b in blocks))

    busiest = m.NewIntVar(0, sum(b.ticks for b in blocks), "busiest_chef")
    for load in loads:
        m.Add(busiest >= load)
    ctx.add_cost("chef_balance", w.chef_balance, busiest)

    # reward: the same chef starts and finishes a start_end step
    by_step: dict[tuple[str, str], dict[str, ChefBlock]] = {}
    for b in blocks:
        if b.kind != "whole":
            by_step.setdefault((b.sv.dish, b.sv.name), {})[b.kind] = b
    for pair in by_step.values():
        if "head" in pair and "tail" in pair:
            for c in range(n_chefs):
                same = m.NewBoolVar(f"same.{pair['head'].sv.name}.{c}")
                m.AddImplication(same, pair["head"].chef[c])
                m.AddImplication(same, pair["tail"].chef[c])
                ctx.add_cost("chef_continuity", -CONTINUITY_REWARD, same)
    assert n == len(blocks)


def _route(ctx: Ctx, c: int, ancestors: dict[tuple[str, str], set[str]]) -> None:
    """Circuit over the blocks chef ``c`` covers: depot (node 0) -> b1 -> b2 -> ... -> depot."""
    m, w, blocks = ctx.model, ctx.problem.weights, ctx.chef_blocks
    arcs: list[tuple[int, int, cp_model.IntVar]] = []
    idle = m.NewBoolVar(f"idle{c}")
    arcs.append((0, 0, idle))
    for i, b in enumerate(blocks, start=1):
        arcs.append((i, i, b.chef[c].Not()))  # type: ignore[arg-type]  # not mine: skip
        first, last = m.NewBoolVar(f"first{c}.{i}"), m.NewBoolVar(f"last{c}.{i}")
        arcs.append((0, i, first))
        arcs.append((i, 0, last))
    for i, a in enumerate(blocks, start=1):
        for j, b in enumerate(blocks, start=1):
            if i == j or _cannot_follow(a, b, ancestors):
                continue
            hop = m.NewBoolVar(f"hop{c}.{i}.{j}")
            m.Add(a.end <= b.start).OnlyEnforceIf(hop)
            arcs.append((i, j, hop))
            if a.sv.spec.step_class != b.sv.spec.step_class:
                ctx.add_cost("chef_switch_class", w.chef_switch_class, hop)
            if a.sv.dish != b.sv.dish:
                ctx.add_cost("chef_switch_dish", w.chef_switch_dish, hop)
    m.AddCircuit(arcs)


def _cannot_follow(a: ChefBlock, b: ChefBlock, ancestors: dict[tuple[str, str], set[str]]) -> bool:
    """True when block ``b`` can never come right after ``a`` (prunes impossible hops)."""
    if a.sv is b.sv:
        return not (a.kind == "head" and b.kind == "tail")
    if a.sv.dish == b.sv.dish and b.sv.name in ancestors[(a.sv.dish, a.sv.name)]:
        return True  # b's step must finish before a's step even starts
    return False


def _ancestors(ctx: Ctx) -> dict[tuple[str, str], set[str]]:
    out: dict[tuple[str, str], set[str]] = {}

    def anc(dish: str, step: str) -> set[str]:
        key = (dish, step)
        if key not in out:
            found: set[str] = set()
            for e in ctx.problem.dishes[dish].steps[step].after:
                found |= {e.step} | anc(dish, e.step)
            out[key] = found
        return out[key]

    for dish, d in ctx.problem.dishes.items():
        for step in d.steps:
            anc(dish, step)
    return out
