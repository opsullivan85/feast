"""Best-effort tags for an imported dish, from what the recipe page says (category, cuisine,
keywords, diets) plus its title and ingredients. A first guess: refine with ``feast tag``."""

from __future__ import annotations

from typing import Any

from feast.importer.nlp import lemma_phrase
from feast.vocab import COURSES, DIETS, KINDS, VIBES, norm

PROTEIN = ("chicken", "beef", "pork", "ham", "turkey", "lamb", "sausage", "bacon", "shrimp",
           "salmon", "fish", "tuna", "tofu", "egg", "steak")  # fmt: skip
CARB = ("rice", "pasta", "macaroni", "spaghetti", "noodle", "potato", "bread", "tortilla",
        "biscuit", "couscous", "quinoa")  # fmt: skip
VEG = ("bok choy", "broccoli", "carrot", "cabbage", "cauliflower", "spinach", "kale", "zucchini",
       "squash", "mushroom", "tomato", "bean", "pea", "asparagus", "corn", "celery", "eggplant",
       "cucumber", "lettuce", "pepper", "pumpkin", "brussels sprout")  # fmt: skip
NOT_VEGETARIAN = PROTEIN[:-2] + ("anchovy", "oyster", "gelatin", "lard", "clam", "crab")
CHILI = ("chili", "chilli", "jalapeno", "cayenne", "sriracha", "gochujang", "red pepper flake")
CUISINE_HINTS = {
    "asian": ("soy sauce", "shaoxing", "mirin", "miso", "gochujang", "fish sauce", "oyster sauce",
              "hoisin", "rice vinegar", "sesame oil"),
    "indian": ("garam masala", "curry powder", "turmeric", "paneer", "ghee"),
    "mexican": ("tortilla", "jalapeno", "salsa", "cumin", "chipotle"),
}  # fmt: skip

CATEGORY_COURSE = {
    "main": "main", "dinner": "main", "entree": "main", "supper": "main", "side": "side",
    "dessert": "dessert", "cake": "dessert", "cookie": "dessert", "pie": "dessert",
    "soup": "soup", "salad": "salad", "appetizer": "starter", "starter": "starter",
    "snack": "snack", "bread": "bread", "breakfast": "breakfast", "brunch": "breakfast",
    "drink": "drink", "beverage": "drink", "cocktail": "drink", "sauce": "sauce",
}  # fmt: skip
TITLE_KIND = {
    "soup": "soup", "stew": "stew", "chili": "stew", "curry": "curry", "pasta": "pasta",
    "macaroni": "pasta", "mac": "pasta", "spaghetti": "pasta", "lasagna": "pasta",
    "noodle": "noodles",
    "rice": "rice-dish", "salad": "salad", "casserole": "casserole", "roast": "roast",
    "roasted": "roast", "stir-fry": "stir-fry", "grill": "grill", "bread": "bread",
    "biscuit": "bread", "roll": "bread", "sandwich": "sandwich", "pie": "pie", "cake": "cake",
    "cookie": "cookie", "pudding": "pudding", "dip": "dip", "dumpling": "dumpling",
    "pizza": "pizza", "taco": "tacos",
}  # fmt: skip
KIND_COURSE = {
    "soup": "soup", "salad": "salad", "bread": "bread", "pie": "dessert", "cake": "dessert",
    "cookie": "dessert", "pudding": "dessert", "dip": "starter",
}  # fmt: skip
KEYWORD_VIBE = {
    "healthy": "light", "light": "light", "comfort food": "comforting", "comfort": "comforting",
    "spicy": "spicy", "festive": "festive", "holiday": "festive", "make ahead": "make-ahead",
    "kid friendly": "kid-friendly", "crowd pleaser": "crowd-pleaser", "quick": "quick",
    "creamy": "creamy", "crispy": "crispy",
}  # fmt: skip


def _as_list(value: Any) -> list[str]:
    if not value:
        return []
    if isinstance(value, str):
        value = value.replace(";", ",").split(",")
    return [str(v).strip().lower() for v in value if str(v).strip()]


def _found(words: tuple[str, ...], items: list[str]) -> list[str]:
    """Lexicon words that appear in the ingredient list, in order of first appearance."""
    hits = []
    for item in items:
        padded = f" {item} "
        for w in words:
            if any(f" {w}{end} " in padded for end in ("", "s", "es")):
                if w not in hits:
                    hits.append(w)
    return hits


def infer_tags(
    title: str,
    ingredients: list[str],
    *,
    category: Any = None,
    cuisine: Any = None,
    keywords: Any = None,
    diets: Any = None,
) -> dict[str, Any]:
    items = [i.lower() for i in ingredients]
    title_words = lemma_phrase(title.replace("-", " ")).split()
    tags: dict[str, Any] = {}

    kind = next((TITLE_KIND[w] for w in title_words if w in TITLE_KIND), None)
    if "stir fry" in " ".join(title_words):
        kind = "stir-fry"
    if kind in KINDS:
        tags["kind"] = kind

    course = None
    for c in _as_list(category):
        course = course or next((v for k, v in CATEGORY_COURSE.items() if k in c), None)
    course = course or KIND_COURSE.get(kind or "")
    if course in COURSES:
        tags["course"] = course

    cuisines = [norm(c) for c in _as_list(cuisine)]
    for name, hints in CUISINE_HINTS.items():
        if not cuisines and _found(hints, items):
            cuisines.append(name)
    if cuisines:
        tags["cuisine"] = cuisines

    protein, veg, carb = _found(PROTEIN, items), _found(VEG, items), _found(CARB, items)
    main = [*protein[:2], *veg[:1], *carb[:1]][:3]
    if tags.get("course") == "dessert":
        main = [m for m in main if m not in carb][:2] or main
    if main:
        tags["main"] = [norm(m) for m in main]
    roles = (
        (["protein"] if protein else [])
        + (["vegetable"] if veg and not protein else [])
        + (
            ["carb"]
            if carb and (kind in ("pasta", "rice-dish", "noodles", "bread") or not protein)
            else []
        )
    )
    if tags.get("course") == "dessert":
        roles = ["treat"]
    if roles:
        tags["role"] = roles

    diet = [d for d in (norm(x) for x in _as_list(diets)) if d in DIETS]
    for d in _as_list(diets):
        for known in DIETS:
            if known.replace("-", " ") in d and known not in diet:
                diet.append(known)
    if not diet and items and not _found(NOT_VEGETARIAN, items):
        diet.append("vegetarian")
    if diet:
        tags["diet"] = diet

    vibes = [KEYWORD_VIBE[k] for k in KEYWORD_VIBE if k in " ".join(_as_list(keywords))]
    if tags.get("course") == "dessert":
        vibes.append("sweet")
    if _found(CHILI, items):
        vibes.append("spicy")
    vibes = [v for v in dict.fromkeys(vibes) if v in VIBES]
    if vibes:
        tags["vibes"] = vibes
    return tags
