"""Heuristic conversion of recipe instructions into a chain of feast steps.

This is a first draft, not an oracle: every step comes out sequential (``after`` the previous
one), so the schedule it allows is always valid but never as parallel as a human would write
it. Edit the generated YAML to split prep work into parallel steps.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z])|\s*;\s*|,?\s+then\s+|,?\s+and then\s+", re.I)
_TIME = re.compile(
    r"(\d+(?:\.\d+)?)(?:\s*(?:-|–|to)\s*(\d+(?:\.\d+)?))?\s*(?:more\s+|additional\s+|extra\s+)?(hours?|hrs?|minutes?|mins?)\b",
    re.I,
)
_TEMP = re.compile(r"(\d{3})\s*(?:°|º|degrees?)?\s*(F|C)\b|(\d{3})\s*(?:°|º|degrees?)", re.I)
_PREHEAT = re.compile(r"\bpre-?heat\b", re.I)


def _has(text: str, words: str) -> bool:
    return re.search(rf"\b(?:{words})\b", text, re.I) is not None


@dataclass
class Draft:
    """One step before it gets a name."""

    text: str
    step_class: str = "general"
    duration: tuple[int, int] = (5, 10)
    chef: str = "active"
    oven: tuple[int, int] | None = None  # temp range, F
    burner: str | None = None
    broiler: bool = False
    hands_off: bool = False  # rest / chill / cool: no chef, no equipment
    verbs: list[str] = field(default_factory=list)

    @property
    def plain(self) -> bool:
        return self.oven is None and self.burner is None and not self.hands_off


def _minutes(text: str) -> tuple[int, int] | None:
    total_lo = total_hi = 0.0
    found = False
    for m in _TIME.finditer(text):
        lo = float(m.group(1))
        hi = float(m.group(2) or m.group(1))
        k = 60 if m.group(3).lower().startswith(("h",)) else 1
        total_lo += lo * k
        total_hi += hi * k
        found = True
    if not found:
        return None
    if total_hi == total_lo:  # a single figure: allow a little slack either side
        slack = max(1, round(total_lo * 0.1))
        return max(1, round(total_lo - slack)), round(total_hi + slack)
    return max(1, round(total_lo)), round(total_hi)


def _temp_f(text: str) -> int | None:
    m = _TEMP.search(text)
    if not m:
        return None
    if m.group(1):
        t, unit = int(m.group(1)), m.group(2).upper()
    else:
        t, unit = int(m.group(3)), "F"
    if unit == "C":
        t = round(t * 9 / 5 + 32)
    return int(round(t / 5) * 5)


def classify(sentence: str, oven_temp: int | None) -> Draft:
    """Turn one sentence into a Draft. ``oven_temp`` is the last oven temperature mentioned."""
    d = Draft(text=sentence.strip().rstrip("."))
    t = _temp_f(sentence)
    mins = _minutes(sentence)
    in_oven = _has(sentence, "oven|bake|baked|baking|roast|roasted|roasting") and not _has(
        sentence, "microwave"
    )
    if _has(sentence, "broil|broiler"):
        d.step_class, d.chef, d.broiler = "baking", "active", True
        d.oven = (450, 500)
        d.duration = mins or (3, 6)
    elif in_oven and (t or oven_temp):
        temp = t or oven_temp or 350
        d.step_class, d.chef = "baking", "start_end"
        d.oven = (temp - 25, temp + 25)
        d.duration = mins or (20, 30)
    elif _has(sentence, "simmer|boil|saut[eé]|fry|sear|brown|steam|reduce|melt|toast|cook"):
        d.step_class = "stove"
        big = _has(sentence, "stockpot|dutch oven|large pot|pasta|noodles|potatoes")
        small = _has(sentence, "melt|small saucepan|butter")
        d.burner = "large" if big else ("small" if small and not big else "medium")
        d.chef = "start_end" if _has(sentence, "simmer|boil|steam|reduce") else "active"
        d.duration = mins or (8, 15)
    elif _has(sentence, "rest|cool|chill|refrigerate|freeze|set|stand|marinate|soak|rise|proof"):
        d.hands_off, d.chef, d.step_class = True, "none", "general"
        d.duration = mins or (10, 20)
    elif _has(sentence, "chop|dice|slice|mince|peel|cut|grate|shred|julienne|trim|core|carve"):
        d.step_class, d.duration = "chopping", mins or (8, 15)
    elif _has(sentence, "mix|whisk|stir|beat|combine|fold|mash|knead|blend|puree|cream"):
        d.step_class, d.duration = "mixing", mins or (5, 10)
    elif _has(sentence, "season|sprinkle|brush|glaze|coat|stuff|measure|gather|toss|rub|dress"):
        d.step_class, d.duration = "gathering", mins or (5, 8)
    elif _has(sentence, "serve|garnish|plate|top with|arrange"):
        d.step_class, d.duration = "serving", mins or (3, 5)
    else:
        d.duration = mins or (5, 10)
    return d


def draft_steps(instructions: list[str]) -> list[Draft]:
    """Split instructions into sentences, classify each, drop pure preheat lines, and merge
    runs of small plain steps of the same class."""
    drafts: list[Draft] = []
    oven_temp: int | None = None
    for block in instructions:
        for sent in _SENT.split(block):
            sent = sent.strip()
            if len(sent) < 4:
                continue
            t = _temp_f(sent)
            if _PREHEAT.search(sent) and not _minutes(sent.split("until")[0]):
                oven_temp = t or oven_temp  # the oven model preheats on its own
                continue
            if t and _has(sent, "oven|bake|roast|temperature|reduce|lower|increase"):
                oven_temp = t
            drafts.append(classify(sent, oven_temp))

    merged: list[Draft] = []
    for d in drafts:
        prev = merged[-1] if merged else None
        if prev and d.plain and prev.plain and d.step_class == prev.step_class:
            prev.text += ". " + d.text
            prev.duration = (prev.duration[0] + d.duration[0], prev.duration[1] + d.duration[1])
            continue
        merged.append(d)
    return merged


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def _step_name(d: Draft, taken: set[str]) -> str:
    base = {
        "baking": "bake" if d.oven else "assemble",
        "stove": "cook",
        "chopping": "chop",
        "mixing": "mix",
        "gathering": "season",
        "serving": "serve",
    }.get(d.step_class, "rest" if d.hands_off else "prep")
    if d.broiler:
        base = "broil"
    if d.oven and not d.broiler:
        base = "roast" if _has(d.text, "roast|roasted|roasting") else "bake"
    elif not (d.oven or d.hands_off):
        # prefer the sentence's own leading verb: "Whisk the eggs" -> whisk
        first = _slug(d.text.split()[0]) if d.text.split() else ""
        if first.isalpha() and 3 <= len(first) <= 10 and first not in ("then", "when", "while"):
            base = first
    name, n = base, 2
    while name in taken:
        name, n = f"{base}_{n}", n + 1
    taken.add(name)
    return name


def to_steps(drafts: list[Draft]) -> dict[str, dict[str, object]]:
    """Name the drafts and chain them. Appends an optional reheat after the last heating step."""
    steps: dict[str, dict[str, object]] = {}
    taken: set[str] = set()
    prev: str | None = None
    last_heat: tuple[str, Draft] | None = None
    for d in drafts:
        name = _step_name(d, taken)
        body: dict[str, object] = {"duration": [d.duration[0], max(d.duration)]}
        body["class"] = d.step_class
        if d.chef != "active":
            body["chef"] = d.chef
        if d.oven:
            body["oven"] = {"temp": [d.oven[0], d.oven[1]]}
        if d.burner:
            body["burner"] = d.burner
        if d.broiler:
            body["uses"] = {"broiler": 1}
        if prev:
            body["after"] = [prev]
        body["text"] = d.text
        steps[name] = body
        prev = name
        if d.oven or d.burner:
            last_heat = (name, d)
    if last_heat:
        name, d = last_heat
        rname = "reheat"
        while rname in steps:
            rname += "_"
        reheat: dict[str, object] = {
            "duration": [10, 15],
            "class": "baking" if d.oven else "stove",
            "chef": "start_end",
            "optional": True,
            "after": [name],
        }
        if d.oven:
            reheat["oven"] = {"temp": [300, 375]}
        else:
            reheat["burner"] = "small"
        steps[rname] = reheat
    return steps
