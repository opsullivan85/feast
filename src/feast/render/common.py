"""Shared plotting helpers: page size, palettes, time axes."""

from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
from matplotlib.axes import Axes  # noqa: E402

from feast.schedule import Schedule  # noqa: E402

LETTER_LANDSCAPE = (11.0, 8.5)
MARGIN_PAD = 2.5  # tight_layout pad: ~0.35in so printers do not clip

_COLORS = ["#e8a33d", "#6aa84f", "#f1c232", "#b48a5a", "#c0504d", "#6fa8dc", "#b4a7d6", "#76a5af"]
_GRAYS = ["#ffffff", "#d9d9d9", "#bfbfbf"]


class Palette:
    """Stable color (or gray, for printing) per dish."""

    def __init__(self, dishes: list[str], *, bw: bool = False) -> None:
        self.bw = bw
        pool = _GRAYS if bw else _COLORS
        self._map = {d: pool[i % len(pool)] for i, d in enumerate(dishes)}
        self.edge = "black"
        self.accent = "black" if bw else "red"

    def __getitem__(self, dish: str) -> str:
        return self._map[dish]


def dishes_in_order(schedule: Schedule) -> list[str]:
    seen: dict[str, None] = {}
    for p in sorted(schedule.placements, key=lambda p: p.start):
        seen.setdefault(p.dish)
    return list(seen)


def style_time_axis(ax: Axes, schedule: Schedule, *, rotate: bool = True) -> None:
    lo, hi = schedule.earliest_start, schedule.serve_at
    step = 30 if hi - lo <= 8 * 60 else 60
    ticks = list(range(lo - lo % step + (step if lo % step else 0), hi + 1, step))
    ax.set_xticks(ticks)
    ax.set_xticklabels([_hm(t) for t in ticks], rotation=45 if rotate else 0)
    ax.set_xlim(lo - 5, hi + 10)
    ax.grid(axis="x", alpha=0.3)


def _hm(minutes: int) -> str:
    h, m = divmod(minutes, 60)
    return f"{(h - 1) % 12 + 1}:{m:02d}"


def serve_line(ax: Axes, schedule: Schedule, pal: Palette) -> None:
    ax.axvline(schedule.serve_at, color=pal.accent, ls="--", lw=1.2)


def draw_oven_dial(ax: Axes, schedule: Schedule) -> None:
    pts = schedule.oven_trajectory
    ax.plot(*zip(*pts, strict=True), color="black", lw=2)
    ax.set_ylabel("Oven dial (°F)")
    ax.set_title("Oven temperature")
    # Label each plateau (2+ consecutive equal readings) once, where it begins.
    labeled: int | None = None
    for k in range(len(pts) - 1):
        (x0, y0), (_, y1) = pts[k], pts[k + 1]
        if y0 == y1 and (labeled is None or abs(y0 - labeled) >= 20):  # skip near-duplicates
            ax.annotate(f"{y0}°", (x0, y0), textcoords="offset points", xytext=(4, 4), fontsize=8)
            labeled = y0
    ax.grid(alpha=0.3)
