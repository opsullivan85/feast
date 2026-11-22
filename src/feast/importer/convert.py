"""RawRecipe (what a scraper returns) -> a feast dish mapping."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from feast.importer.ingredients import parse_ingredient
from feast.importer.steps import draft_steps, to_steps


@dataclass
class RawRecipe:
    title: str
    ingredients: list[str]
    instructions: list[str]
    source: str | None = None
    servings: int | None = None
    notes: list[str] = field(default_factory=list)


def slugify(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_") or "dish"


def parse_servings(yields: str | None) -> int | None:
    m = re.search(r"\d+", yields or "")
    return int(m.group()) if m else None


def recipe_to_dish(raw: RawRecipe) -> dict[str, Any]:
    """Dish mapping that validates against :class:`feast.spec.schema.Dish`."""
    steps = to_steps(draft_steps(raw.instructions))
    if not steps:
        steps = {"make": {"duration": [20, 30], "class": "general"}}
    heats = any("oven" in s or "burner" in s for s in steps.values())
    dish: dict[str, Any] = {"title": raw.title}
    if raw.source:
        dish["source"] = raw.source
    if raw.servings:
        dish["servings"] = raw.servings
    if heats:
        dish["hot_hold"] = 30
    dish["ingredients"] = [
        {k: v for k, v in parse_ingredient(line).items() if v is not None}
        for line in raw.ingredients
    ]
    dish["steps"] = steps
    return dish
