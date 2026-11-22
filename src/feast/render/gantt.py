"""Page 1: oven dial on top, one Gantt row per step below."""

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
    draw_oven_dial,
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
        draw_oven_dial(axes[0][0], schedule)

    rows = [p for d in dishes for p in schedule.by_dish(d)]
    for i, p in enumerate(reversed(rows)):
        ax_g.barh(i, p.end - p.start, left=p.start, height=0.9, **pal.style(p.dish))
        who = "/".join(dict.fromkeys(p.block_chefs)) or "no chef"
        label = f"{who} · {p.duration}m"
        if p.duration >= 25:
            ax_g.text(
                (p.start + p.end) / 2,
                i,
                label,
                ha="center",
                va="center",
                fontsize=7,
                bbox=pal.label_box,
            )
        elif p.start - schedule.earliest_start < 30:  # no room on the left: use the right
            ax_g.text(p.end + 1.5, i, label, ha="left", va="center", fontsize=7)
        else:  # too narrow for text: put it just left of the bar
            ax_g.text(p.start - 1.5, i, label, ha="right", va="center", fontsize=7)
    shown = list(reversed(rows))
    for i in range(1, len(shown)):  # a thin rule between one dish's rows and the next's
        if shown[i].dish != shown[i - 1].dish:
            ax_g.axhline(i - 0.5, color="dimgray", lw=0.6, zorder=1.5)
    ax_g.set_yticks(range(len(rows)))
    ax_g.set_yticklabels([p.label for p in reversed(rows)], fontsize=7)
    ax_g.set_ylim(-0.55, len(rows) - 0.45)
    ax_g.set_title("Cook schedule (bar label: chef · minutes)")
    style_time_axis(ax_g, schedule)
    serve_line(ax_g, schedule, pal)
    ax_g.set_xlabel("Time (PM)")
    fig.tight_layout(pad=MARGIN_PAD)
    return fig
