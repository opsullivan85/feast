"""Sum the ingredients of a meal into one shopping list."""

from __future__ import annotations

import re
from collections import defaultdict

from feast.spec.schema import Problem

# canonical unit -> (family, size in the family's base unit)
_VOLUME = {
    "tsp": 1.0,
    "tbsp": 3.0,
    "fl oz": 6.0,
    "cup": 48.0,
    "pint": 96.0,
    "quart": 192.0,
    "gallon": 768.0,
    "ml": 0.2029,
    "l": 202.9,
}  # fmt: skip  (base: tsp)
_WEIGHT = {"oz": 1.0, "lb": 16.0, "g": 0.03527, "kg": 35.27}  # base: oz
_AISLES = [
    ("produce", "onion garlic carrot potato celery lettuce spinach kale tomato pepper lemon lime "
     "apple orange cranberr herb parsley thyme sage rosemary basil cilantro mushroom squash "
     "pumpkin broccoli cabbage cucumber ginger scallion shallot leek bean sprout pear banana"),
    ("meat & fish", "chicken turkey ham beef pork bacon sausage lamb salmon shrimp fish"),
    ("dairy & eggs", "milk butter cream cheese yogurt egg sour"),
    ("baking", "flour sugar yeast baking vanilla cocoa chocolate cornstarch cornmeal oat"),
    ("spices", "salt pepper paprika cumin cinnamon nutmeg oregano clove cayenne powder seasoning"),
]  # fmt: skip


def _aisle(item: str) -> str:
    for aisle, words in _AISLES:
        if any(w in item for w in words.split()):
            return aisle
    return "other"


def _singular(item: str) -> str:
    return re.sub(r"(?<=[^s])(?:es|s)$", "", item) if len(item) > 3 else item


def _fmt(q: float) -> str:
    r = round(q * 4) / 4  # nearest quarter
    whole, frac = int(r), r - int(r)
    f = {0.25: "¼", 0.5: "½", 0.75: "¾"}.get(frac, "")
    return f"{whole or ''}{f}" or "0"


def _pretty(total: float, family: str) -> tuple[float, str]:
    table, base = (_VOLUME, "tsp") if family == "volume" else (_WEIGHT, "oz")
    best = base
    for unit, size in sorted(table.items(), key=lambda kv: kv[1]):
        if unit in ("fl oz", "ml", "g", "l", "kg"):
            continue  # kitchen units only: tsp/tbsp/cup/pint/quart/gallon, oz/lb
        if total >= size * 0.95:
            best = unit
    return total / table[best], best


def shopping_list(problem: Problem, scale: float = 1.0) -> str:
    """Text shopping list grouped by aisle. Same item in compatible units is summed
    (cups with tablespoons, pounds with ounces); counts and unknown units stay separate."""
    totals: dict[tuple[str, str], float] = defaultdict(float)  # (item, family-or-unit) -> amount
    uses: dict[str, set[str]] = defaultdict(set)
    plain: dict[str, set[str]] = defaultdict(set)
    missing: list[str] = []
    for dish_name, dish in problem.dishes.items():
        if not dish.ingredients:
            missing.append(dish_name)
        for ing in dish.ingredients:
            item = _singular(ing.item)
            uses[item].add(dish_name)
            if ing.quantity is None:
                plain[item].add(ing.text or ing.item)
                continue
            q = ing.quantity * scale
            if ing.unit in _VOLUME:
                totals[(item, "volume")] += q * _VOLUME[ing.unit]
            elif ing.unit in _WEIGHT:
                totals[(item, "weight")] += q * _WEIGHT[ing.unit]
            else:
                totals[(item, ing.unit or "")] += q

    rows: dict[str, list[str]] = defaultdict(list)
    for item in sorted(uses):
        parts: list[str] = []
        for (it, key), amount in sorted(totals.items()):
            if it != item:
                continue
            if key in ("volume", "weight"):
                q, unit = _pretty(amount, key)
                parts.append(f"{_fmt(q)} {unit}")
            else:
                parts.append(f"{_fmt(amount)} {key}".strip())
        if not parts and item in plain:
            parts.append("to taste / as needed")
        used_in = ", ".join(sorted(uses[item]))
        rows[_aisle(item)].append(f"  [ ] {' + '.join(parts) or '-'}  {item}   ({used_in})")

    lines = [f"Shopping list: {problem.name}" + (f"  (x{scale:g})" if scale != 1 else "")]
    for aisle in [a for a, _ in _AISLES] + ["other"]:
        if rows.get(aisle):
            lines += ["", aisle.upper(), *rows[aisle]]
    if missing:
        lines += ["", "No ingredient list for: " + ", ".join(missing)]
    return "\n".join(lines) + "\n"
