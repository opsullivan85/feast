"""Pydantic models for the declarative kitchen problem.

All times are minutes. Clock times (``serve_at``) are minutes after midnight and may be
written ``"19:00"`` in YAML. Anything that is a range accepts either a scalar ``n`` (meaning
exactly n) or ``[lo, hi]``.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)

from feast.vocab import COURSES, DIETS, ROLES, VIBES, norm


def _to_range(v: Any) -> Any:
    if isinstance(v, bool):
        raise ValueError("expected a number or [lo, hi]")
    if isinstance(v, int | float):
        return (v, v)
    return v


def _to_clock(v: Any) -> Any:
    if isinstance(v, str) and ":" in v:
        h, m = v.split(":")
        return int(h) * 60 + int(m)
    return v


# An inclusive (lo, hi) range of whole numbers; scalars are accepted for lo == hi.
IntRange = Annotated[tuple[int, int], BeforeValidator(_to_range)]
Clock = Annotated[int, BeforeValidator(_to_clock)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Size(StrEnum):
    """Burner sizes; a step asking for a size can use that size or larger."""

    small = "small"
    medium = "medium"
    large = "large"

    @property
    def rank(self) -> int:
        return ("small", "medium", "large").index(self.value)


class Attention(StrEnum):
    """How much a chef is tied up by a step."""

    active = "active"  # busy the whole step (chopping, stirring)
    start_end = "start_end"  # needed to start it and to finish it (roasting)
    none = "none"  # nobody needed (resting, cooling)


class Ramp(_Model):
    """How fast the oven dial moves, in degrees F per minute."""

    up: float = 10.0
    down: float = 4.0


class Oven(_Model):
    slots: int = Field(3, ge=1)
    temp_range: tuple[int, int] = (150, 500)
    ambient: int = 70
    ramp: Ramp = Ramp()
    # Most food can go in while the oven is still climbing (or falling) to its temperature: a
    # step's temperature window is only enforced from this many minutes after it starts.
    # (A step can override this with ``oven: {settle: N}``; 0 = the dial must be right from the
    # first minute.)
    settle: int = Field(10, ge=0)
    # Once the dial arrives at a temperature it stays there at least this many minutes before
    # moving again, so there are no instantaneous peaks or dips. 0 = no minimum.
    min_hold: int = Field(15, ge=0)


class Burner(_Model):
    name: str
    size: Size


class Chef(_Model):
    name: str
    # step class -> weight (positive = likes, negative = avoids). Never affects feasibility.
    preferences: dict[str, float] = {}


class Kitchen(_Model):
    chefs: list[Chef] = Field(min_length=1)
    oven: Oven | None = None
    burners: list[Burner] = []
    pools: dict[str, int] = {}  # generic capacity resources, e.g. {broiler: 1}


class OvenNeed(_Model):
    slots: int = Field(1, ge=1)
    temp: IntRange  # acceptable dial range (after the settle period, see Oven.settle)
    settle: int | None = Field(None, ge=0)  # minutes at the start the dial may be outside it


class Edge(_Model):
    """Dependency on another step in the same dish, with optional lag bounds (minutes)."""

    step: str
    min_lag: int = Field(0, ge=0)
    max_lag: int | None = Field(None, ge=0)  # 0/0 = must start exactly when predecessor ends

    @model_validator(mode="after")
    def _check(self) -> Edge:
        if self.max_lag is not None and self.max_lag < self.min_lag:
            raise ValueError("max_lag < min_lag")
        return self


def _to_edge(v: Any) -> Any:
    return {"step": v} if isinstance(v, str) else v


class Step(_Model):
    text: str | None = None  # what to do, in words (shown on checklists; not used by the solver)
    # What kind of work this is; chefs' preferences are keyed on this.
    step_class: str = Field("general", alias="class")
    duration: IntRange
    chef: Attention = Attention.active
    oven: OvenNeed | None = None
    burner: Size | None = None
    uses: dict[str, int] = {}
    after: list[Annotated[Edge, BeforeValidator(_to_edge)]] = []
    # Optional steps (e.g. reheats) are only scheduled when the solver needs them.
    optional: bool = False
    # Does this step leave the dish hot? Defaults to "uses the oven or a burner".
    heat: bool | None = None

    @field_validator("duration")
    @classmethod
    def _dur(cls, v: tuple[int, int]) -> tuple[int, int]:
        if v[0] <= 0 or v[1] < v[0]:
            raise ValueError("duration must satisfy 0 < lo <= hi")
        return v

    @property
    def heats(self) -> bool:
        return self.heat if self.heat is not None else (self.oven or self.burner) is not None


class Ingredient(_Model):
    quantity: float | None = Field(None, ge=0)
    unit: str | None = None
    item: str
    note: str | None = None
    text: str | None = None  # the original line, if imported


class Provenance(_Model):
    """Where an imported dish came from and what was done to it (written by ``feast import``)."""

    url: str
    retrieved_at: str  # ISO 8601, UTC
    site: str | None = None
    author: str | None = None
    original_title: str | None = None
    source_sha256: str  # of the recipe as scraped (title, ingredients, instructions)
    generated_sha256: str  # of the dish as generated; if it differs now, the file was hand-edited
    importer: str  # e.g. "feast 0.1.0 / recipe-scrapers 15.11.0"


class Tags(_Model):
    """Searchable metadata about a dish (all optional). See feast.vocab for the vocabularies."""

    course: str | None = None  # starter, main, side, soup, dessert, ...
    role: list[str] = []  # protein, carb, vegetable, ...
    cuisine: list[str] = []  # chinese, indian, italian, american, ... (groups: asian, ...)
    kind: str | None = None  # soup, pasta, stir-fry, pie, ...
    main: list[str] = []  # primary ingredients: chicken, rice
    diet: list[str] = []  # vegetarian, gluten-free, ...
    vibes: list[str] = []  # light, hearty, comforting, spicy, ...

    @model_validator(mode="before")
    @classmethod
    def _scalars(cls, data: Any) -> Any:
        if isinstance(data, dict):  # allow `role: protein` as well as `role: [protein]`
            data = dict(data)
            for k in ("role", "cuisine", "main", "diet", "vibes"):
                if isinstance(data.get(k), str):
                    data[k] = [x.strip() for x in data[k].split(",") if x.strip()]
        return data

    @field_validator("course")
    @classmethod
    def _course(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = norm(v)
        if v not in COURSES:
            raise ValueError(f"unknown course '{v}'; use one of: {', '.join(COURSES)}")
        return v

    @field_validator("kind")
    @classmethod
    def _kind(cls, v: str | None) -> str | None:
        return norm(v) if v else None

    @field_validator("role", "diet", "vibes", "cuisine", "main")
    @classmethod
    def _lists(cls, v: list[str], info: ValidationInfo) -> list[str]:
        out = list(dict.fromkeys(norm(x) for x in v))
        closed = {"role": ROLES, "diet": DIETS, "vibes": VIBES}.get(info.field_name or "")
        bad = [x for x in out if closed is not None and x not in closed]
        if bad:
            raise ValueError(
                f"unknown {info.field_name} {bad}; use one of: {', '.join(closed or ())}"
            )
        return out


class Dish(_Model):
    title: str | None = None
    tags: Tags = Tags()
    provenance: Provenance | None = None
    servings: int | None = Field(None, gt=0)
    ingredients: list[Ingredient] = []
    steps: dict[str, Step] = Field(min_length=1)
    # The dish must have been heated within this many minutes of serving (forces a
    # reheat step if one exists). None = no limit.
    hot_hold: int | None = Field(None, ge=0)


class Weights(_Model):
    """Soft-objective weights. All are costs per unit (lower total = better)."""

    optional_step: float = 90  # per optional step used (e.g. a reheat)
    temp_reversal: float = 60  # per oven up/down direction change
    temp_variation: float = 0.2  # per degree F of oven dial movement
    temp_change: float = 30  # per separate dial adjustment (a run of consecutive moving ticks)
    span: float = 1  # per tick between first start and serving
    freshness: float = 1  # per tick between a dish's last heating and serving
    duration_deviation: float = 1  # per tick a step strays from its range midpoint
    # Chef costs. A chef preference of weight w on a step class is worth w * chef_preference per
    # tick spent on it, so e.g. a liked 4-tick chop earns 2 * 1 * 4 = 8 cost units back.
    chef_preference: float = 1
    chef_switch_class: float = 15  # per change of task type (chopping -> frying) for a chef
    chef_switch_dish: float = 10  # per change of dish for a chef
    # Evenness of workload: cost per tick of the busiest chef's attended time. Total work is
    # fixed, so this pushes toward an even split; raise it to share work more strictly, lower
    # it to let preferences/switching concentrate work on one person.
    chef_balance: float = 10


class Problem(_Model):
    name: str = "feast"
    serve_at: Clock
    earliest_start: Clock
    tick_minutes: int = Field(5, ge=1)
    # True when the meal file said ``serve_at: asap``: the solver finds the earliest finish
    # time (``serve_at`` then holds a provisional far-off bound until it does).
    asap: bool = False
    # "joint": who does what is planned together with timing, so the solver can line up same-type
    # and same-dish work for one person (best results, slower). "after": timing first, then
    # assign chefs to the fixed schedule (fast; switching can only be reduced by reshuffling).
    chef_planning: Literal["joint", "after"] = "joint"
    kitchen: Kitchen
    dishes: dict[str, Dish] = Field(min_length=1)
    weights: Weights = Weights()
