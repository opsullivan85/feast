"""Parse free-text ingredient lines ("1 1/2 cups all-purpose flour, sifted") into fields."""

from __future__ import annotations

import re
from fractions import Fraction

_UNICODE = {
    "½": "1/2", "⅓": "1/3", "⅔": "2/3", "¼": "1/4", "¾": "3/4", "⅕": "1/5", "⅛": "1/8",
    "⅜": "3/8", "⅝": "5/8", "⅞": "7/8",
}  # fmt: skip

# canonical unit -> spellings (lowercase, no trailing period)
_UNITS = {
    "tsp": ["tsp", "teaspoon", "teaspoons", "t"],
    "tbsp": ["tbsp", "tablespoon", "tablespoons", "tbs", "tbl", "T"],
    "cup": ["cup", "cups", "c"],
    "fl oz": ["fl oz", "fluid ounce", "fluid ounces"],
    "pint": ["pint", "pints", "pt"],
    "quart": ["quart", "quarts", "qt"],
    "gallon": ["gallon", "gallons", "gal"],
    "ml": ["ml", "milliliter", "milliliters", "millilitre", "millilitres"],
    "l": ["l", "liter", "liters", "litre", "litres"],
    "oz": ["oz", "ounce", "ounces"],
    "lb": ["lb", "lbs", "pound", "pounds"],
    "g": ["g", "gram", "grams"],
    "kg": ["kg", "kilogram", "kilograms"],
    "pinch": ["pinch", "pinches"],
    "dash": ["dash", "dashes"],
    "clove": ["clove", "cloves"],
    "can": ["can", "cans"],
    "package": ["package", "packages", "pkg", "packet", "packets"],
    "stick": ["stick", "sticks"],
    "slice": ["slice", "slices"],
    "head": ["head", "heads"],
    "bunch": ["bunch", "bunches"],
    "sprig": ["sprig", "sprigs"],
    "stalk": ["stalk", "stalks"],
    "jar": ["jar", "jars"],
}
_UNIT_OF = {s.lower(): canon for canon, names in _UNITS.items() for s in names}
_UNIT_OF.pop("t", None)  # too ambiguous ("t" / "T"); treat as part of the name

_NUM = r"(?:\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?)"
_QTY = re.compile(rf"^\s*({_NUM})(?:\s*(?:-|–|to)\s*({_NUM}))?\s*", re.I)


def _to_float(text: str) -> float:
    return float(sum(Fraction(p) for p in text.split()))


def _normalize(line: str) -> str:
    for ch, rep in _UNICODE.items():
        line = re.sub(rf"(\d)\s*{ch}", rf"\1 {rep}", line)  # "1½" -> "1 1/2"
        line = line.replace(ch, rep)
    return re.sub(r"\s+", " ", line).strip()


def parse_ingredient(line: str) -> dict[str, object]:
    """Best-effort split into ``quantity`` (a number, or the upper end of a range),
    ``unit`` (canonical or None), ``item`` and ``note``. Never raises: if nothing parses, the
    whole line becomes the item."""
    text = _normalize(line)
    out: dict[str, object] = {"text": line.strip()}
    quantity: float | None = None
    m = _QTY.match(text)
    if m:
        quantity = _to_float(m.group(2) or m.group(1))
        text = text[m.end() :]

    notes: list[str] = []

    def take_paren(mo: re.Match[str]) -> str:
        notes.append(mo.group(1).strip())
        return " "

    unit: str | None = None
    # "1 (14 oz) can tomatoes": the parenthetical is a size note, the unit follows it
    text = re.sub(r"\(([^)]*)\)", take_paren, text).strip()
    m = re.match(r"([A-Za-z]+(?: oz)?)\.?\s+", text + " ")
    if m:
        for cand in (m.group(1).lower(), m.group(1).split()[0].lower()):
            if cand in _UNIT_OF:
                unit = _UNIT_OF[cand]
                text = (text + " ")[len(m.group(0)) if cand == m.group(1).lower() else len(cand) :]
                text = text.strip().removeprefix("of ").strip()
                break
    item, _, tail = text.partition(",")
    if tail.strip():
        notes.append(tail.strip())
    item = re.sub(r"\b(?:to taste|as needed|for serving|for garnish)\b", "", item).strip(" .;")
    item = re.sub(r"^(?:(?:large|medium|small|fresh|whole|ripe|big)\s+)+", "", item) or line.strip()
    out.update(quantity=quantity, unit=unit, item=item.lower())
    if notes:
        out["note"] = "; ".join(notes)
    return out
