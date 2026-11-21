"""Shared state while building the CP-SAT model."""

from __future__ import annotations

from dataclasses import dataclass, field

from ortools.sat.python import cp_model

from feast.solver.grid import Grid
from feast.spec.schema import Problem, Step


@dataclass
class StepVars:
    dish: str
    name: str
    spec: Step
    start: cp_model.IntVar
    end: cp_model.IntVar
    size: cp_model.IntVar
    present: cp_model.IntVar  # BoolVar; fixed true for required steps
    interval: cp_model.IntervalVar
    size_range: tuple[int, int]
    burner_choice: dict[str, cp_model.IntVar] = field(default_factory=dict)  # burner -> literal


@dataclass
class ChefBlock:
    """A span of time in which one chef is physically tied up by a step."""

    sv: StepVars
    kind: str  # "whole" (active step), "head" (start of start_end) or "tail" (its end)
    start: cp_model.LinearExprT
    size: cp_model.LinearExprT
    end: cp_model.LinearExprT
    present: cp_model.IntVar  # literal
    interval: cp_model.IntervalVar
    ticks: int  # nominal length, used to weigh preferences and workload
    chef: dict[int, cp_model.IntVar] = field(default_factory=dict)  # chef index -> literal


@dataclass
class Ctx:
    problem: Problem
    grid: Grid
    model: cp_model.CpModel
    steps: dict[tuple[str, str], StepVars]
    # Cost terms (already integer-scaled) by objective component name.
    costs: dict[str, list[cp_model.LinearExpr]] = field(default_factory=dict)
    chef_blocks: list[ChefBlock] = field(default_factory=list)
    oven_temps: list[cp_model.IntVar] = field(default_factory=list)
    oven_hot: list[cp_model.IntVar] = field(default_factory=list)  # literal: dial above ambient

    COST_SCALE = 10

    def add_cost(self, name: str, weight: float, expr: cp_model.LinearExpr) -> None:
        w = round(weight * self.COST_SCALE)
        if w:  # (a negative weight is a reward)
            self.costs.setdefault(name, []).append(w * expr)


def build_step_vars(
    p: Problem, grid: Grid, model: cp_model.CpModel
) -> dict[tuple[str, str], StepVars]:
    out: dict[tuple[str, str], StepVars] = {}
    for dn, dish in p.dishes.items():
        for sn, s in dish.steps.items():
            lo, hi = grid.duration_ticks(*s.duration)
            start = model.NewIntVar(0, grid.n_ticks - lo, f"{dn}.{sn}.start")
            size = model.NewIntVar(lo, hi, f"{dn}.{sn}.size")
            end = model.NewIntVar(lo, grid.n_ticks, f"{dn}.{sn}.end")
            present = model.NewBoolVar(f"{dn}.{sn}.present")
            if s.optional:
                # Absent steps are pinned so they add no symmetry and no cost.
                model.Add(start == 0).OnlyEnforceIf(present.Not())
                model.Add(size == (lo + hi) // 2).OnlyEnforceIf(present.Not())
            else:
                model.Add(present == 1)
            iv = model.NewOptionalIntervalVar(start, size, end, present, f"{dn}.{sn}.iv")
            out[(dn, sn)] = StepVars(dn, sn, s, start, end, size, present, iv, (lo, hi))
    return out
