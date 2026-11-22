"""Sum the ingredients of a meal into one shopping list (pint does the unit arithmetic)."""

from __future__ import annotations

from collections import defaultdict

from feast.importer.nlp import lemma_phrase, ureg
from feast.spec.schema import Problem

# display units, smallest first: the largest one the total reaches is used
_VOLUME = ["teaspoon", "tablespoon", "cup", "quart", "gallon"]
_MASS = ["ounce", "pound"]


def _dimension(unit: str | None) -> str | None:
    """'volume' / 'mass' for measures pint understands, else None (counts: clove, can...)."""
    if not unit:
        return None
    try:
        dim = ureg.Unit(unit).dimensionality
    except Exception:  # unknown to pint
        return None
    if dim == ureg.liter.dimensionality:
        return "volume"
    if dim == ureg.gram.dimensionality:
        return "mass"
    return None


def _fmt(q: float) -> str:
    r = round(q * 4) / 4  # nearest quarter
    whole, frac = int(r), r - int(r)
    return f"{whole or ''}{ {0.25: '¼', 0.5: '½', 0.75: '¾'}.get(frac, '') }" or "0"


def _show(total: object, dim: str) -> str:
    """Express a pint quantity in the largest sensible kitchen unit."""
    ladder = _VOLUME if dim == "volume" else _MASS
    best = ladder[0]
    for u in ladder:
        if total.to(u).magnitude >= 0.95:  # type: ignore[attr-defined]
            best = u
    return f"{_fmt(total.to(best).magnitude)} {best}"  # type: ignore[attr-defined]


def shopping_list(problem: Problem, scale: float = 1.0) -> str:
    """Alphabetical shopping list. The same item in compatible units is summed (cups with
    tablespoons, pounds with ounces); counts and unrecognised units stay as written."""
    amounts: dict[tuple[str, str], object] = {}
    counts: dict[tuple[str, str], float] = defaultdict(float)
    uses: dict[str, set[str]] = defaultdict(set)
    loose: set[str] = set()
    missing: list[str] = []
    for dish_name, dish in problem.dishes.items():
        if not dish.ingredients:
            missing.append(dish_name)
        for ing in dish.ingredients:
            item = lemma_phrase(ing.item)
            uses[item].add(dish_name)
            if ing.quantity is None:
                loose.add(item)
                continue
            q = ing.quantity * scale
            dim = _dimension(ing.unit)
            if dim and ing.unit:
                key = (item, dim)
                amounts[key] = amounts.get(key, 0 * ureg(ing.unit)) + q * ureg(ing.unit)
            else:
                counts[(item, ing.unit or "")] += q

    lines = [f"Shopping list: {problem.name}" + (f"  (x{scale:g})" if scale != 1 else ""), ""]
    for item in sorted(uses):
        parts = [_show(v, k[1]) for k, v in sorted(amounts.items()) if k[0] == item]
        parts += [
            f"{_fmt(v)} {unit}".strip() for (it, unit), v in sorted(counts.items()) if it == item
        ]
        if not parts and item in loose:
            parts = ["as needed"]
        lines.append(f"  [ ] {' + '.join(parts)}  {item}   ({', '.join(sorted(uses[item]))})")
    if missing:
        lines += ["", "No ingredient list for: " + ", ".join(missing)]
    return "\n".join(lines) + "\n"
