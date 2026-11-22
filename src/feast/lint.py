"""Quality checks for a library dish: is it complete, sensible, and cookable on its own?"""

from __future__ import annotations

import re
from pathlib import Path

from feast.catalog import describe
from feast.meals import build_problem
from feast.solver import Infeasible, solve
from feast.spec.errors import ProblemError

FRAGMENT_STEPS = {"add", "general", "turn", "set", "let", "put", "place", "bring", "stir_2"}
NAME = re.compile(r"[a-z0-9]+(_[a-z0-9]+)+")


def lint_dish(name: str, roots: list[Path], *, solve_alone: bool = True) -> list[str]:
    """Problems found with a dish (empty = good)."""
    problems: list[str] = []
    if not NAME.fullmatch(name):
        problems.append("name must be lowercase_with_underscores, at least two words")
    info = describe(name, roots)
    if info.error or info.dish is None:
        return [*problems, f"does not load: {info.error or 'unknown dish'}"]
    dish, t = info.dish, info.tags
    if not dish.ingredients:
        problems.append("no ingredient list")
    for facet, value in (("course", t.course), ("kind", t.kind)):
        if not value:
            problems.append(f"tag '{facet}' missing")
    for facet, values in (
        ("role", t.role),
        ("cuisine", t.cuisine),
        ("main", t.main),
        ("vibes", t.vibes),
    ):
        if not values:
            problems.append(f"tag '{facet}' missing")
    n = len(dish.steps)
    if not 2 <= n <= 10:
        problems.append(f"{n} steps (expected 2 to 10: merge or add steps)")
    bad = sorted(s for s in dish.steps if s in FRAGMENT_STEPS or re.fullmatch(r".*_\d+", s))
    if bad:
        problems.append(f"fragment step names {bad}: name steps for the real action")
    if not 3 <= info.active_min <= 150:
        problems.append(f"{info.active_min} min hands-on looks wrong (expected 3 to 150)")
    if not dish.provenance:
        problems.append("no provenance (not imported with feast import)")
    if solve_alone and not problems:
        try:
            problem = build_problem(
                [name],
                roots,
                overrides={"earliest_start": "08:00", "serve_at": "+12h"},
            ).model_copy(update={"chef_planning": "after"})
            solve(problem, time_limit=8, assign=False)
        except (ProblemError, Infeasible) as e:
            problems.append(f"cannot be scheduled on its own: {str(e).splitlines()[0]}")
    return problems
