"""RawRecipe (what a scraper returns) -> a feast dish mapping."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from importlib import metadata
from typing import Any

from feast.importer.ingredients import parse_ingredient
from feast.importer.steps import draft_steps, to_steps
from feast.importer.tags import infer_tags


@dataclass
class RawRecipe:
    title: str
    ingredients: list[str]
    instructions: list[str]
    source: str | None = None
    servings: int | None = None
    site: str | None = None
    author: str | None = None
    retrieved_at: str | None = None  # ISO 8601 UTC
    category: str | None = None
    cuisine: str | None = None
    keywords: str | None = None
    diets: str | None = None
    notes: list[str] = field(default_factory=list)


def slugify(title: str) -> str:
    """A descriptive dish name from a recipe title ("Best Easy Homemade Pumpkin Pie Recipe" ->
    "pumpkin_pie"): filler words dropped, at most six words."""
    filler = {"recipe", "best", "easy", "homemade", "the", "a", "perfect", "simple", "ultimate",
              "how", "to", "make", "classic-style", "quick"}  # fmt: skip
    words = [w for w in re.sub(r"[^a-z0-9]+", " ", title.lower()).split() if w not in filler]
    return "_".join(words[:6]) or "dish"


def check_name(name: str) -> None:
    """Dish names must be descriptive enough to stay unique among hundreds of dishes."""
    from feast.spec.errors import ProblemError

    if not re.fullmatch(r"[a-z0-9]+(_[a-z0-9]+)+", name):
        raise ProblemError(
            f"dish name '{name}' must be lowercase_with_underscores and at least two words, "
            "descriptive enough to stay unique among hundreds of dishes, e.g. "
            "baked_spiral_ham_glazed, steamed_garlic_bok_choy, pumpkin_pie_classic"
        )


def parse_servings(yields: str | None) -> int | None:
    m = re.search(r"\d+", yields or "")
    return int(m.group()) if m else None


def digest(data: Any) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def importer_version() -> str:
    return (
        f"feast {metadata.version('feast')} / recipe-scrapers {metadata.version('recipe-scrapers')}"
    )


def generated_digest(dish: dict[str, Any]) -> str:
    """Hash of a dish minus its provenance block: changes iff someone edited the dish."""
    return digest({k: v for k, v in dish.items() if k != "provenance"})


def recipe_to_dish(raw: RawRecipe) -> dict[str, Any]:
    """Dish mapping that validates against :class:`feast.spec.schema.Dish`."""
    steps = to_steps(draft_steps(raw.instructions))
    if not steps:
        steps = {"make": {"duration": [20, 30], "class": "general"}}
    heats = any("oven" in s or "burner" in s for s in steps.values())
    dish: dict[str, Any] = {"title": raw.title}
    if raw.servings:
        dish["servings"] = raw.servings
    tags = infer_tags(
        raw.title,
        [str(parse_ingredient(i)["item"]) for i in raw.ingredients],
        category=raw.category,
        cuisine=raw.cuisine,
        keywords=raw.keywords,
        diets=raw.diets,
    )
    if tags:
        dish["tags"] = tags
    if heats and tags.get("course") not in ("dessert", "salad"):  # those are not served hot
        dish["hot_hold"] = 30
    dish["ingredients"] = [
        {k: v for k, v in parse_ingredient(line).items() if v is not None}
        for line in raw.ingredients
    ]
    dish["steps"] = steps
    if raw.source:
        dish = {
            "provenance": {
                "url": raw.source,
                "retrieved_at": raw.retrieved_at or "",
                **({"site": raw.site} if raw.site else {}),
                **({"author": raw.author} if raw.author else {}),
                "original_title": raw.title,
                "source_sha256": digest(
                    {"title": raw.title, "ingredients": raw.ingredients, "steps": raw.instructions}
                ),
                "generated_sha256": generated_digest(dish),
                "importer": importer_version(),
            },
            **dish,
        }
    return dish
