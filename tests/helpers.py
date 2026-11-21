"""Tiny builders for solver tests."""

from __future__ import annotations

from typing import Any

from feast.spec import parse_problem


def problem(
    dishes: dict[str, Any],
    *,
    chefs: int = 2,
    oven: dict | None = None,
    burners: list | None = None,
    pools: dict | None = None,
    start: str = "17:00",
    serve: str = "19:00",
    tick: int = 5,
    weights: dict | None = None,
):
    kitchen: dict[str, Any] = {"chefs": [{"name": f"chef{i}"} for i in range(chefs)]}
    if oven is not None:
        kitchen["oven"] = oven
    if burners:
        kitchen["burners"] = burners
    if pools:
        kitchen["pools"] = pools
    data: dict[str, Any] = {
        "serve_at": serve,
        "earliest_start": start,
        "tick_minutes": tick,
        "kitchen": kitchen,
        "dishes": {k: {"steps": v} if "steps" not in v else v for k, v in dishes.items()},
    }
    if weights:
        data["weights"] = weights
    return parse_problem(data)
