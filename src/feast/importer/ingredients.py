"""Parse free-text ingredient lines ("1 1/2 cups all-purpose flour, sifted") into fields,
using ingredient-slicer, then normalise units with pint and nouns with spaCy."""

from __future__ import annotations

from typing import Any

from ingredient_slicer import IngredientSlicer

from feast.importer.nlp import lemma_phrase


def _number(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def parse_ingredient(line: str) -> dict[str, object]:
    """``quantity`` (a range gives its mean), ``unit`` (a pint unit name, or a count word
    such as "clove" / "can"), ``item``, optional ``note``, and the original ``text``."""
    out: dict[str, object] = {"text": line.strip()}
    try:
        got = IngredientSlicer(line).to_json()
    except Exception:  # unparseable junk: keep the whole line as the item
        got = {}
    quantity = _number(got.get("quantity"))
    unit = got.get("standardized_unit") or None
    item = str(got.get("food") or line).strip()
    notes: list[str] = []
    sec_q, sec_u = got.get("secondary_quantity"), got.get("secondary_unit")
    if quantity is None:
        unit = None  # "to taste", "a pinch": no amount to total up
    if sec_q and sec_u:  # "1 (14 oz) can tomatoes": keep the other measure as a note
        notes.append(f"{sec_q} {sec_u}")
    item_lemma = lemma_phrase(item)
    if unit:
        unit_lemma = lemma_phrase(str(unit))
        if item_lemma == unit_lemma:
            unit = None  # "2 eggs": the noun is the counted thing
        else:
            first, _, rest = item.partition(" ")
            if rest and lemma_phrase(first) == unit_lemma:
                item_lemma = lemma_phrase(rest)  # "cloves garlic" -> "garlic"
    out.update(quantity=quantity, unit=unit, item=item_lemma or line.strip().lower())
    note = "; ".join(n for n in notes if n)
    if note:
        out["note"] = note
    return out
