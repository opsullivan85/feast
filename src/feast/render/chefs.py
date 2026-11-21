"""Page 2: one swim-lane per chef, showing when each is actually tied up."""

from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from feast.render.common import (  # noqa: E402
    LETTER_LANDSCAPE,
    MARGIN_PAD,
    Palette,
    dishes_in_order,
    serve_line,
    style_time_axis,
)
from feast.schedule import Placement, Schedule  # noqa: E402

BAR_H = 0.28
FONT = 7
LEVEL_H = 0.11  # vertical room per label level (two lines of text)
MAX_LEVELS = 6


def _layout_labels(
    schedule: Schedule, chef: str, span: int
) -> list[tuple[int, int, Placement, int, float]]:
    """(start, end, placement, level, label_x) per block; labels go on the lowest free level."""
    placed: list[list[tuple[float, float]]] = [[] for _ in range(MAX_LEVELS)]
    lo_x, hi_x = schedule.earliest_start - 5, schedule.serve_at + 10
    out: list[tuple[int, int, Placement, int, float]] = []
    for s, e, p in schedule.chef_sequence(chef):
        dish, step = p.dish.replace("_", " "), p.step.replace("_", " ")
        width = max(len(dish), len(step)) * FONT * 0.27 * span / 300
        # keep the label inside the plot even for blocks at the very edge
        x = min(max((s + e) / 2, lo_x + width / 2), hi_x - width / 2)
        lo, hi = x - width / 2, x + width / 2
        level = next(
            (k for k in range(MAX_LEVELS) if all(hi < a or lo > b for a, b in placed[k])),
            MAX_LEVELS - 1,
        )
        placed[level].append((lo, hi))
        out.append((s, e, p, level, x))
    return out


def plot_chefs(schedule: Schedule, *, bw: bool = False) -> Figure:
    dishes = dishes_in_order(schedule)
    pal = Palette(dishes, bw=bw)
    chefs = schedule.chefs()
    fig, ax = plt.subplots(figsize=LETTER_LANDSCAPE)
    span = schedule.serve_at - schedule.earliest_start + 15

    # Stack lanes bottom-up, each only as tall as its own labels need.
    labels = {c: _layout_labels(schedule, c, span) for c in chefs}
    lane_y: dict[str, float] = {}
    y = 0.0
    for chef in reversed(chefs):
        lane_y[chef] = y
        top_level = max((lv for *_, lv, _ in labels[chef]), default=0)
        y += BAR_H / 2 + 0.12 + (top_level + 1) * LEVEL_H + 0.3

    for chef in chefs:
        base = lane_y[chef]
        for s, e, p, level, x in labels[chef]:
            ax.barh(base, e - s, left=s, height=BAR_H, **pal.style(p.dish))
            ly = base + BAR_H / 2 + 0.05 + level * LEVEL_H
            ax.plot([(s + e) / 2, x], [base + BAR_H / 2, ly], color="gray", lw=0.5, zorder=0)
            ax.text(
                x,
                ly,
                f"{p.dish.replace('_', ' ')}\n{p.step.replace('_', ' ')}",
                ha="center",
                va="bottom",
                fontsize=FONT,
                linespacing=0.95,
                bbox=pal.label_box,
                zorder=3,
            )

    ax.set_yticks(list(lane_y.values()))
    ax.set_yticklabels(list(lane_y), fontsize=11)
    ax.set_ylim(-0.4, y - 0.1)
    ax.set_title("Chef workload (bars = time a chef is actually tied up; gaps = free)")
    ax.legend(
        [pal.swatch(d) for d in dishes],
        dishes,
        loc="upper center",
        ncol=6,
        fontsize=8,
        bbox_to_anchor=(0.5, -0.12),
    )
    style_time_axis(ax, schedule)
    serve_line(ax, schedule, pal)
    fig.tight_layout(pad=MARGIN_PAD)
    return fig
