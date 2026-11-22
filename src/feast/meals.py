"""Assemble meals from library dishes: write meal files, or build a problem in memory."""

from __future__ import annotations

import difflib
from pathlib import Path
from typing import Any

import yaml

from feast.catalog import exists
from feast.spec.compose import available, compose
from feast.spec.errors import ProblemError
from feast.spec.load import parse_problem, prepare
from feast.spec.schema import Problem


def check_dishes(dishes: list[str], roots: list[Path]) -> None:
    """Raise a ProblemError naming unknown dishes, with close matches."""
    known = available(roots, "dish")
    msgs = []
    for d in dishes:
        if not exists(d, roots):
            hint = difflib.get_close_matches(d, known, n=3)
            msgs.append(
                f"unknown dish '{d}'" + (f" (did you mean {', '.join(hint)}?)" if hint else "")
            )
    if msgs:
        raise ProblemError("\n".join(msgs))


def meal_data(
    name: str,
    dishes: list[str],
    *,
    kitchen: str | None = None,
    chefs: str | list[str] | None = None,
    serve_at: str | None = None,
    start: str | None = None,
) -> dict[str, Any]:
    """The meal file's content: just dishes, plus whatever differs from feast.yaml."""
    data: dict[str, Any] = {"name": name.replace("_", " ").title()}
    if kitchen:
        data["kitchen"] = kitchen
    if chefs:
        data["chefs"] = [c.strip() for c in chefs.split(",")] if isinstance(chefs, str) else chefs
    if serve_at:
        data["serve_at"] = serve_at
    if start:
        data["earliest_start"] = start
    data["dishes"] = list(dishes)
    return data


def write_meal(
    name: str,
    dishes: list[str],
    roots: list[Path],
    *,
    out_dir: Path = Path("meals"),
    force: bool = False,
    **kw: Any,
) -> Path:
    check_dishes(dishes, roots)
    target = out_dir / f"{name}.yaml"
    if target.exists() and not force:
        raise ProblemError(f"{target} exists (use --force)")
    out_dir.mkdir(parents=True, exist_ok=True)
    target.write_text(yaml.safe_dump(meal_data(name, dishes, **kw), sort_keys=False))
    return target


def build_problem(
    dishes: list[str],
    roots: list[Path],
    *,
    meal_dir: Path = Path("meals"),
    overrides: dict[str, Any] | None = None,
) -> Problem:
    """A problem for these dishes with the project defaults and any overrides (kitchen, chefs,
    earliest_start, serve_at); nothing is written."""
    data = prepare({"dishes": list(dishes)}, meal_dir / "x.yaml", overrides)
    return parse_problem(compose(data, roots))
