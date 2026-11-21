"""Page 1: oven dial on top, one Gantt row per step below."""

from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.axes import Axes  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from feast.render.common import (  # noqa: E402
    LETTER_LANDSCAPE,
    MARGIN_PAD,
    Palette,
    dishes_in_order,
    serve_line,
    style_time_axis,
)
from feast.schedule import Schedule  # noqa: E402


def plot_gantt(schedule: Schedule, *, bw: bool = False) -> Figure:
    dishes = dishes_in_order(schedule)
    pal = Palette(dishes, bw=bw)
    has_oven = bool(schedule.oven_trajectory)
    fig, axes = plt.subplots(
        2 if has_oven else 1,
        1,
        figsize=LETTER_LANDSCAPE,
        sharex=True,
        gridspec_kw={"height_ratios": [1, 2.4]} if has_oven else None,
        squeeze=False,
    )
    ax_g = axes[-1][0]
    if has_oven:
        _oven_panel(axes[0][0], schedule)

    rows = [p for d in dishes for p in schedule.by_dish(d)]
    for i, p in enumerate(reversed(rows)):
        ax_g.barh(
            i, p.end - p.start, left=p.start, color=pal[p.dish], edgecolor=pal.edge, height=0.9
        )
        who = "/".join(dict.fromkeys(p.block_chefs)) or "-"
        label = f"{who} · {p.duration}m"
        if p.duration >= 25:
            ax_g.text((p.start + p.end) / 2, i, label, ha="center", va="center", fontsize=7)
        else:  # too narrow for text: put it just left of the bar
            ax_g.text(p.start - 1.5, i, label, ha="right", va="center", fontsize=7)
    ax_g.set_yticks(range(len(rows)))
    ax_g.set_yticklabels([p.label for p in reversed(rows)], fontsize=7)
    ax_g.set_ylim(-0.55, len(rows) - 0.45)
    ax_g.set_title("Cook schedule (bar label: chef · minutes)")
    style_time_axis(ax_g, schedule)
    serve_line(ax_g, schedule, pal)
    ax_g.set_xlabel("Time (PM)")
    fig.tight_layout(pad=MARGIN_PAD)
    return fig


def _oven_panel(ax: Axes, schedule: Schedule) -> None:
    pts = schedule.oven_trajectory
    ax.plot(*zip(*pts, strict=True), color="black", lw=2)
    ax.set_ylabel("Oven dial (°F)")
    ax.set_title("Oven temperature")
    # Label each plateau (2+ consecutive equal readings) once, where it begins.
    labeled = None
    for k in range(len(pts) - 1):
        (x0, y0), (_, y1) = pts[k], pts[k + 1]
        if y0 == y1 and y0 != labeled:
            ax.annotate(f"{y0}°", (x0, y0), textcoords="offset points", xytext=(4, 4), fontsize=8)
            labeled = y0
    ax.grid(alpha=0.3)
