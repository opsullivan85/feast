"""The controlled vocabulary for dish tags (``tags:`` in a dish file).

Closed lists keep searching reliable (a typo is an error, not a lost dish); ``cuisine``,
``kind`` and ``main`` are open, but normalised to lowercase-with-hyphens.
"""

from __future__ import annotations

COURSES = (
    "starter", "main", "side", "soup", "salad", "bread", "dessert", "drink", "sauce",
    "breakfast", "snack", "staple",
)  # fmt: skip
ROLES = ("protein", "carb", "vegetable", "fruit", "sauce", "dairy", "treat")
DIETS = ("vegetarian", "vegan", "pescatarian", "gluten-free", "dairy-free", "nut-free")
VIBES = (
    "light", "hearty", "comforting", "fresh", "rich", "savory", "sweet", "spicy", "tangy",
    "smoky", "creamy", "crispy", "festive", "fancy", "quick", "make-ahead", "crowd-pleaser",
    "kid-friendly", "warm", "cold",
)  # fmt: skip
# What kind of dish it is (open list: these are the usual values)
KINDS = (
    "soup", "stew", "curry", "pasta", "noodles", "rice-dish", "salad", "casserole", "roast",
    "stir-fry", "grill", "bake", "bread", "sandwich", "pie", "cake", "cookie", "pudding",
    "dip", "sauce", "dumpling", "pizza", "tacos", "egg-dish", "vegetables",
)  # fmt: skip

# Searching `cuisine:asian` also finds chinese, japanese, ... dishes.
CUISINE_GROUPS = {
    "asian": ("chinese", "japanese", "korean", "thai", "vietnamese", "filipino", "indonesian",
              "taiwanese", "malaysian"),
    "south-asian": ("indian", "pakistani", "bangladeshi", "sri-lankan", "nepalese"),
    "european": ("italian", "french", "spanish", "german", "british", "irish", "polish", "greek",
                 "portuguese"),
    "mediterranean": ("italian", "greek", "spanish", "turkish", "lebanese", "moroccan"),
    "middle-eastern": ("lebanese", "turkish", "israeli", "persian", "egyptian", "moroccan"),
    "latin-american": ("mexican", "brazilian", "peruvian", "argentinian", "cuban", "colombian"),
    "north-american": ("american", "southern", "cajun", "tex-mex", "canadian"),
}  # fmt: skip

# Facets computed from the steps, searchable as `uses:oven`, `effort:low`, `time:quick`
DERIVED = {
    "uses": ("oven", "stove", "no-cook", "rice-cooker", "broiler"),
    "effort": ("low", "medium", "high"),  # hands-on minutes: <= 20, <= 45, more
    "time": ("quick", "moderate", "long"),  # start to finish: <= 45, <= 120, more
}

# Search keys (and aliases) -> the facet they filter on
FACET_ALIASES = {
    "course": "course", "role": "role", "cuisine": "cuisine", "kind": "kind", "type": "kind",
    "main": "main", "ingredient": "main", "diet": "diet", "vibe": "vibes", "vibes": "vibes",
    "uses": "uses", "effort": "effort", "time": "time",
}  # fmt: skip


def norm(value: str) -> str:
    return "-".join(value.lower().replace("_", " ").split())
