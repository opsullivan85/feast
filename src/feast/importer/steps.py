"""Heuristic conversion of recipe instructions into a chain of feast steps.

This is a first draft, not an oracle: every step comes out sequential (``after`` the previous
one), so the schedule it allows is always valid but never as parallel as a human would write
it. Edit the generated YAML to split prep work into parallel steps.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from fractions import Fraction
from typing import TYPE_CHECKING

from feast.importer.nlp import pipeline, ureg

if TYPE_CHECKING:
    from spacy.tokens import Span, Token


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
    verb: str = ""  # lemma of the cooking verb, used to name the step

    @property
    def plain(self) -> bool:
        return self.oven is None and self.burner is None and not self.hands_off


# What each cooking verb (by lemma) means. This is vocabulary, not parsing: spaCy finds the
# verbs and their word forms; these sets say what kind of work they are.
_OVEN = {"bake", "roast"}
_BROIL = {"broil"}
_STOVE = {"simmer", "boil", "saute", "sauté", "fry", "sear", "brown", "steam", "reduce", "melt",
          "toast", "poach", "blanch", "sweat", "cook", "heat", "caramelize"}  # fmt: skip
_STOVE_SLOW = {"simmer", "boil", "steam", "reduce", "poach"}  # need only a glance now and then
_REST = {"rest", "cool", "chill", "refrigerate", "freeze", "marinate", "soak", "rise", "proof",
         "set", "stand", "thaw"}  # fmt: skip
_CHOP = {"chop", "dice", "slice", "mince", "peel", "cut", "grate", "shred", "julienne", "trim",
         "core", "carve", "zest", "halve", "crush", "seed"}  # fmt: skip
_MIX = {"mix", "whisk", "stir", "beat", "combine", "fold", "mash", "knead", "blend", "puree",
        "cream", "add", "pour", "whip"}  # fmt: skip
_GATHER = {"season", "sprinkle", "brush", "glaze", "coat", "stuff", "measure", "gather", "rub",
           "dress", "toss", "spread", "drizzle", "layer", "dust", "dip"}  # fmt: skip
_SERVE = {"serve", "garnish", "plate", "top", "arrange"}
_SETTING = {"preheat", "heat", "set", "turn", "reduce", "lower", "increase", "raise", "adjust"}
_POT = {"pot", "stockpot", "dutch"}
_PAN = {"pan", "skillet", "saucepan", "saucepot", "wok", "stovetop", "stove"}
_ACTIONS = {"bring"} | (
    _OVEN | _BROIL | _STOVE | _REST | _CHOP | _MIX | _GATHER | _SERVE | _SETTING | {"preheat"}
)
_JOIN = {"to", "-", "–", "or"}  # "40 to 50", "15-20", "5 or 10"
_FILLER = {"more", "additional", "extra", "another", "about"}


def _numbers_before(tokens: list[Token], end: int) -> tuple[float, float] | None:
    """The number or range written just before tokens[end]: "40 to 50", "1 1/2", "15-20"."""

    def read(i: int) -> tuple[float, int] | None:  # a number ending at i (maybe "1 1/2")
        total, seen = 0.0, False
        while i >= 0 and tokens[i].like_num:
            try:
                total += float(Fraction(tokens[i].text.replace(",", "")))
            except ValueError:
                return None
            seen = True
            i -= 1
        return (total, i) if seen else None

    i = end - 1
    while i >= 0 and tokens[i].lemma_.lower() in _FILLER:
        i -= 1
    hi = read(i)
    if hi is None:
        return None
    if hi[1] >= 0 and tokens[hi[1]].text.lower() in _JOIN:
        lo = read(hi[1] - 1)
        if lo:
            return lo[0], hi[0]
    return hi[0], hi[0]


def _minutes(tokens: list[Token]) -> tuple[int, int] | None:
    """Total time stated in the clause, as a (low, high) range in minutes."""
    lo = hi = 0.0
    found = False
    for i, tok in enumerate(tokens):
        unit = {"minute": "minute", "min": "minute", "hour": "hour", "hr": "hour"}.get(
            tok.lemma_.lower()
        )
        nums = _numbers_before(tokens, i) if unit else None
        if unit and nums:
            lo += ureg.Quantity(nums[0], unit).to("minute").magnitude
            hi += ureg.Quantity(nums[1], unit).to("minute").magnitude
            found = True
    if not found:
        return None
    if lo == hi:  # a single figure: allow a little slack either side
        slack = max(1, round(lo * 0.1))
        return max(1, round(lo - slack)), round(hi + slack)
    return max(1, round(lo)), round(hi)


def _temp_f(tokens: list[Token]) -> int | None:
    """An oven temperature in the clause ("375°F", "200 degrees C"), in °F to the nearest 5."""
    for i, tok in enumerate(tokens):
        if not (tok.like_num and re.fullmatch(r"\d{3}", tok.text)):
            continue
        rest = [t.text.lower().strip(".") for t in tokens[i + 1 : i + 4]]
        scale = next((r[0] for r in rest if r in ("f", "c", "fahrenheit", "celsius")), None)
        if scale is None and not any(r in ("°", "º", "degree", "degrees") for r in rest):
            continue
        q = ureg.Quantity(float(tok.text), "degC" if scale in ("c", "celsius") else "degF")
        return int(round(q.to("degF").magnitude / 5) * 5)
    return None


def _is_action(t: Token, clause: list[Token]) -> bool:
    """A cooking verb used as a command ("bake", "stir"), not a gerund or noun ("baking
    powder", "melted butter") and not "bring together"."""
    if t.pos_ != "VERB" or t.tag_ not in ("VB", "VBP") or t.lemma_.lower() not in _ACTIONS:
        return False
    return t.lemma_.lower() != "bring" or any(
        x.lemma_.lower() in ("boil", "simmer") for x in clause
    )


def _clauses(sentence: Span) -> list[list[Token]]:
    """Split a sentence into one token list per cooking verb ("reduce ... and roast ...")."""
    toks = [t for t in sentence if not t.is_space]
    starts = [i for i, t in enumerate(toks) if _is_action(t, toks)]
    if not starts:
        return [toks] if toks else []
    # words before the first verb ("Meanwhile," / "You") belong with it
    bounds = [0, *starts[1:], len(toks)]
    out = []
    for a, b in zip(bounds, bounds[1:], strict=False):
        clause = toks[a:b]
        while clause and (clause[-1].pos_ in ("CCONJ", "PUNCT") or clause[-1].lower_ == "then"):
            clause = clause[:-1]  # "..., then" / "... and": the joiner belongs to no step
        out.append(clause)
    return out


def _text(tokens: list[Token]) -> str:
    text = "".join(t.text_with_ws for t in tokens).strip(" ,;.:")
    return text[:1].upper() + text[1:]


def classify(tokens: list[Token], oven_temp: int | None) -> Draft | None:
    """One clause -> a Draft, or None if it only sets the oven (preheat / change temperature)."""
    verb = next((t for t in tokens if _is_action(t, tokens)), None)
    lemmas = {t.lemma_.lower() for t in tokens}
    d = Draft(text=_text(tokens))
    t = _temp_f(tokens)
    mins = _minutes(tokens)
    if verb is None:
        # no cooking verb: a heading or aside ("Baking dish", "Serve with") unless it has a time
        if mins is None:
            return None
        d.duration = mins
        return d
    v = verb.lemma_.lower()
    if v == "bring":  # "bring to a boil"
        v = "boil"
    d.verb = v
    if "oven" in lemmas and v in _SETTING and not mins:
        return None  # "preheat the oven to 400", "reduce the oven to 375": the dial handles it
    if v in _BROIL:
        d.step_class, d.broiler, d.oven = "baking", True, (450, 500)
        d.duration = mins or (3, 6)
    elif v in _OVEN or ("oven" in lemmas and v in _STOVE | _SETTING):
        temp = t or oven_temp or 350
        d.step_class, d.chef, d.oven = "baking", "start_end", (temp - 25, temp + 25)
        d.duration = mins or (20, 30)
    elif v in _STOVE and (v != "cook" or lemmas & (_POT | _PAN)):
        d.step_class = "stove"
        d.burner = "large" if lemmas & _POT else ("small" if v == "melt" else "medium")
        d.chef = "start_end" if v in _STOVE_SLOW else "active"
        d.duration = mins or (8, 15)
    elif v in _REST:
        d.step_class, d.chef, d.hands_off, d.duration = "general", "none", True, mins or (10, 20)
    elif v in _CHOP:
        d.step_class, d.duration = "chopping", mins or (8, 15)
    elif v in _MIX:
        d.step_class, d.duration = "mixing", mins or (5, 10)
    elif v in _GATHER:
        d.step_class, d.duration = "gathering", mins or (5, 8)
    elif v in _SERVE:
        d.step_class, d.duration = "serving", mins or (3, 5)
    else:
        d.duration = mins or (5, 10)
    return d


def _as_command(text: str) -> str:
    """Recipe steps are imperatives ("Roast for 40 minutes"); the small spaCy model tags the
    leading verb as a noun unless it sees a subject, so give it one."""
    text = text.strip()
    return "You " + text[:1].lower() + text[1:] if text else text


def draft_steps(instructions: list[str]) -> list[Draft]:
    """Parse instructions into clauses, classify each, track the oven temperature, and merge
    runs of small plain steps of the same class."""
    nlp = pipeline()
    drafts: list[Draft] = []
    oven_temp: int | None = None
    for block in instructions:
        sentences = [s.text for s in nlp(block).sents]
        for sent in (nlp(_as_command(text)) for text in sentences):
            for clause in _clauses(sent[:]):
                if clause and clause[0].text == "You":
                    clause = clause[1:]
                if not clause:
                    continue
                t = _temp_f(clause)
                if t:
                    oven_temp = t
                d = classify(clause, oven_temp)
                if d is not None and len(d.text) > 3:
                    drafts.append(d)

    merged: list[Draft] = []
    for d in drafts:
        prev = merged[-1] if merged else None
        if prev and d.plain and prev.plain and d.step_class == prev.step_class:
            prev.text += ". " + d.text
            prev.duration = (prev.duration[0] + d.duration[0], prev.duration[1] + d.duration[1])
            continue
        merged.append(d)
    return merged


def _step_name(d: Draft, taken: set[str]) -> str:
    base = d.verb or d.step_class
    if d.oven and not d.broiler:
        base = base if base in ("bake", "roast") else "bake"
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
