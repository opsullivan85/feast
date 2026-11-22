"""Load a YAML file into a validated :class:`Problem`, with cross-reference checks."""

from __future__ import annotations

from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from feast.spec.compose import compose, library_roots, with_defaults
from feast.spec.errors import ProblemError
from feast.spec.schema import Problem
from feast.times import resolve_times


def prepare(data: Any, meal_path: Path, overrides: dict[str, Any] | None = None) -> Any:
    """A meal's data with ``feast.yaml`` defaults, then command-line overrides (kitchen, chefs,
    earliest_start, serve_at), applied and the friendly times resolved."""
    data = with_defaults(data, meal_path)
    if isinstance(data, dict):
        data = {**data, **{k: v for k, v in (overrides or {}).items() if v is not None}}
        data = resolve_times(data)
    return data


def load_problem(
    path: str | Path,
    library: str | Path | None = None,
    overrides: dict[str, Any] | None = None,
) -> Problem:
    """Load a problem file. References to kitchens / chefs / dishes are resolved from the
    library (see :mod:`feast.spec.compose`); a fully inline file works too. ``overrides``
    replace the file's kitchen / chefs / earliest_start / serve_at (see ``feast solve --start``)."""
    path = Path(path)
    with open(path) as f:
        data = yaml.safe_load(f)
    return parse_problem(compose(prepare(data, path, overrides), library_roots(path, library)))


def parse_problem(data: Any) -> Problem:
    try:
        problem = Problem.model_validate(data)
    except ValidationError as e:
        raise ProblemError(str(e)) from e
    _check(problem)
    return problem


def _check(p: Problem) -> None:
    errs: list[str] = []
    k = p.kitchen
    if p.earliest_start >= p.serve_at:
        errs.append("earliest_start must be before serve_at")
    if (p.serve_at - p.earliest_start) % p.tick_minutes:
        errs.append("serve_at - earliest_start must be a multiple of tick_minutes")
    if len({c.name for c in k.chefs}) != len(k.chefs):
        errs.append("duplicate chef names")
    if len({b.name for b in k.burners}) != len(k.burners):
        errs.append("duplicate burner names")
    for d_name, dish in p.dishes.items():
        graph: dict[str, set[str]] = {}
        for s_name, s in dish.steps.items():
            where = f"{d_name}.{s_name}"
            graph[s_name] = {e.step for e in s.after}
            for e in s.after:
                if e.step not in dish.steps:
                    errs.append(f"{where}: unknown predecessor '{e.step}'")
                elif e.step == s_name:
                    errs.append(f"{where}: depends on itself")
                elif dish.steps[e.step].optional:
                    errs.append(f"{where}: cannot depend on optional step '{e.step}'")
            if s.optional and not s.after:
                errs.append(f"{where}: optional step needs at least one 'after' predecessor")
            if s.oven is not None:
                if k.oven is None:
                    errs.append(f"{where}: needs the oven but the kitchen has none")
                else:
                    lo, hi = k.oven.temp_range
                    if (
                        s.oven.temp[0] > s.oven.temp[1]
                        or s.oven.temp[0] < lo
                        or s.oven.temp[1] > hi
                    ):
                        errs.append(f"{where}: oven temp {s.oven.temp} outside oven range {lo, hi}")
                    if s.oven.slots > k.oven.slots:
                        errs.append(
                            f"{where}: needs {s.oven.slots} oven slots, oven has {k.oven.slots}"
                        )
            if s.burner is not None and not any(b.size.rank >= s.burner.rank for b in k.burners):
                errs.append(f"{where}: no burner of size {s.burner.value} or larger")
            for pool, n in s.uses.items():
                if pool not in k.pools:
                    errs.append(
                        f"{where}: this kitchen has no '{pool}' "
                        f"(its pools: {', '.join(k.pools) or 'none'})"
                    )
                elif n > k.pools[pool]:
                    errs.append(f"{where}: needs {n} of '{pool}', kitchen has {k.pools[pool]}")
            if k.oven is not None and s.oven is not None:
                for e in s.after:
                    pred = dish.steps.get(e.step)
                    if pred is None or pred.oven is None or e.max_lag is None:
                        continue
                    # back-to-back oven steps: the dial must be able to get from one window to
                    # the other in the time allowed (one tick between steps, plus any lag)
                    settle = s.oven.settle if s.oven.settle is not None else k.oven.settle
                    room = p.tick_minutes + e.max_lag + settle
                    drop = pred.oven.temp[0] - s.oven.temp[1]
                    rise = s.oven.temp[0] - pred.oven.temp[1]
                    if drop > k.oven.ramp.down * room:
                        errs.append(
                            f"{where}: after '{e.step}' the oven must cool {drop}F within "
                            f"{room} min but only manages {k.oven.ramp.down * room:g}F "
                            "(widen the temperature windows or allow a larger max_lag)"
                        )
                    if rise > k.oven.ramp.up * room:
                        errs.append(
                            f"{where}: after '{e.step}' the oven must heat {rise}F within "
                            f"{room} min but only manages {k.oven.ramp.up * room:g}F"
                        )
            lo_d, hi_d = s.duration
            if hi_d < p.tick_minutes:
                errs.append(f"{where}: duration {s.duration} is shorter than one tick")
        try:
            TopologicalSorter(graph).prepare()
        except CycleError as e:
            errs.append(f"{d_name}: dependency cycle {e.args[1]}")
        if dish.hot_hold is not None and not any(s.heats for s in dish.steps.values()):
            errs.append(f"{d_name}: hot_hold set but no step heats the dish")
    if errs:
        raise ProblemError("\n".join(errs))
