"""Browse the dish library: summaries, search and sorting (shared by the CLI and the TUI)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from pydantic import ValidationError

from feast.spec.compose import _lookup, available, find
from feast.spec.errors import ProblemError
from feast.spec.schema import Dish, Size, Tags
from feast.vocab import CUISINE_GROUPS, FACET_ALIASES, norm

SORTS = ("name", "active", "total", "temp")


@dataclass
class DishInfo:
    name: str
    title: str = ""
    site: str = ""
    url: str = ""
    servings: int | None = None
    ingredients: list[str] = field(default_factory=list)
    active_min: int = 0  # minutes of hands-on chef time (start_end steps count 10)
    total_min: int = 0  # longest chain of steps, ignoring optional reheats
    oven_temp: tuple[int, int] | None = None  # lowest / highest oven temperature used
    oven_slots: int = 0  # most racks needed at once
    burners: list[str] = field(default_factory=list)  # burner sizes needed
    appliances: list[str] = field(default_factory=list)  # kitchen pools used (rice-cooker, ...)
    classes: list[str] = field(default_factory=list)
    tags: Tags = field(default_factory=Tags)
    imported: bool = False
    tuned: bool = False
    error: str = ""
    dish: Dish | None = None

    @property
    def needs_oven(self) -> bool:
        return self.oven_temp is not None

    def facets(self) -> dict[str, set[str]]:
        """Facet -> values: the dish's tags plus facets derived from its steps. A cuisine also
        matches its groups (chinese -> asian)."""
        t = self.tags
        cuisine = set(t.cuisine) | {
            g for g, members in CUISINE_GROUPS.items() if set(t.cuisine) & set(members)
        }
        uses = set()
        if self.oven_temp:
            uses.add("oven")
        if self.burners:
            uses.add("stove")
        uses |= set(self.appliances)
        effort = "low" if self.active_min <= 20 else "medium" if self.active_min <= 45 else "high"
        span = "quick" if self.total_min <= 45 else "moderate" if self.total_min <= 120 else "long"
        return {
            "course": {t.course} if t.course else set(),
            "role": set(t.role),
            "cuisine": cuisine,
            "kind": {t.kind} if t.kind else set(),
            "main": set(t.main),
            "diet": set(t.diet),
            "vibes": set(t.vibes),
            "uses": uses or {"no-cook"},
            "effort": {effort},
            "time": {span},
        }

    def text(self) -> str:
        """Everything searchable, lowercased."""
        t = self.tags
        tag_words = [t.course or "", t.kind or "", *t.role, *t.cuisine, *t.main, *t.diet, *t.vibes]
        parts = [self.name, self.title, self.site, *self.ingredients, *self.classes, *tag_words]
        return " ".join(parts).lower()


def describe(name: str, roots: list[Path]) -> DishInfo:
    info = DishInfo(name=name)
    try:
        dish = Dish.model_validate(_lookup("dish", name, roots))
    except (ProblemError, ValidationError) as e:
        info.error = str(e).splitlines()[0]
        return info
    info.dish = dish
    info.title = dish.title or name.replace("_", " ")
    info.tags = dish.tags
    info.servings = dish.servings
    info.ingredients = [i.item for i in dish.ingredients]
    prov = dish.provenance
    if prov:
        info.url, info.site, info.imported = prov.url, prov.site or "", True
    from feast.spec.compose import find_override

    info.tuned = find_override(name, roots) is not None
    steps = {n: s for n, s in dish.steps.items() if not s.optional}
    mid = {n: (s.duration[0] + s.duration[1]) // 2 for n, s in steps.items()}
    info.active_min = sum(
        mid[n] if s.chef.value == "active" else 10 if s.chef.value == "start_end" else 0
        for n, s in steps.items()
    )
    finish: dict[str, int] = {}

    def end(n: str) -> int:
        if n not in finish:
            finish[n] = mid[n] + max(
                (end(e.step) for e in steps[n].after if e.step in steps), default=0
            )
        return finish[n]

    info.total_min = max((end(n) for n in steps), default=0)
    temps = [t for s in steps.values() if s.oven for t in s.oven.temp]
    info.oven_temp = (min(temps), max(temps)) if temps else None
    info.oven_slots = max((s.oven.slots for s in steps.values() if s.oven), default=0)
    order = [s.value for s in Size]
    info.burners = sorted({s.burner.value for s in steps.values() if s.burner}, key=order.index)
    info.classes = sorted({s.step_class for s in steps.values()})
    info.appliances = sorted({p.replace("_", "-") for s in steps.values() for p in s.uses})
    return info


def list_dishes(roots: list[Path]) -> list[DishInfo]:
    return [describe(n, roots) for n in available(roots, "dish")]


def _has(facets: dict[str, set[str]], facet: str, value: str) -> bool:
    """Does the dish have this facet value? ``main`` also matches a word of a hyphenated
    ingredient, so ``main:rice`` finds brown-rice, basmati-rice and rice-vermicelli."""
    if value in facets[facet]:
        return True
    return facet == "main" and any(value in m.split("-") for m in facets[facet])


def search(
    infos: list[DishInfo],
    query: str = "",
    *,
    oven: bool | None = None,
    max_active: int | None = None,
    max_total: int | None = None,
    sort: str = "name",
) -> list[DishInfo]:
    """Every word of ``query`` must appear in the dish's name / title / ingredients / tags.
    ``-word`` excludes; ``key:value`` filters on a facet (``cuisine:asian role:protein
    vibe:light uses:stove effort:low``), and ``-key:value`` excludes it."""
    want: list[str] = []
    avoid: list[str] = []
    include: list[tuple[str, str]] = []  # (facet, value) that must hold
    exclude: list[tuple[str, str]] = []
    for word in query.lower().split():
        neg = word.startswith("-") and len(word) > 1
        body = word[1:] if neg else word
        key, _, value = body.partition(":")
        if value and key in FACET_ALIASES:
            (exclude if neg else include).append((FACET_ALIASES[key], norm(value)))
        elif neg:
            avoid.append(body)
        else:
            want.append(body)
    out = []
    for i in infos:
        text = i.text()
        if any(w not in text for w in want) or any(w in text for w in avoid):
            continue
        facets = i.facets()
        if not all(_has(facets, f, v) for f, v in include) or any(
            _has(facets, f, v) for f, v in exclude
        ):
            continue
        if oven is not None and i.needs_oven != oven:
            continue
        if max_active is not None and i.active_min > max_active:
            continue
        if max_total is not None and i.total_min > max_total:
            continue
        out.append(i)
    keys = {
        "name": lambda i: i.name,
        "active": lambda i: (i.active_min, i.name),
        "total": lambda i: (i.total_min, i.name),
        "temp": lambda i: (i.oven_temp[1] if i.oven_temp else 0, i.name),
    }
    return sorted(out, key=keys[sort])


def exists(name: str, roots: list[Path]) -> bool:
    return find("dish", name, roots) is not None
