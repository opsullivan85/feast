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
from feast.schedule import Placement, Schedule  # noqa: E402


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

    # One header row per dish (its name, once), then a row per step labelled by step name.
    entries: list[tuple[str, Placement | None]] = []
    for d in dishes:
        entries.append((d, None))
        entries += [(d, p) for p in schedule.by_dish(d)]
    entries.reverse()  # y grows upward, so the first dish ends up on top
    for i, (_, p) in enumerate(entries):
        if p is None:
            continue
        ax_g.barh(i, p.end - p.start, left=p.start, height=0.9, **pal.style(p.dish))
        who = "/".join(dict.fromkeys(p.block_chefs)) or "no chef"
        label = f"{who} · {p.duration}m"
        span = schedule.serve_at - schedule.earliest_start + 15
        if len(label) * 7 * 0.27 * span / 300 <= p.duration:  # text fits inside the bar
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
    for i, (_, p) in enumerate(entries):
        if p is None and i < len(entries) - 1:  # a thin rule above each dish but the first
            ax_g.axhline(i + 0.5, color="dimgray", lw=0.6, zorder=1.5)
    ax_g.set_yticks(range(len(entries)))
    ax_g.set_yticklabels(
        [d.replace("_", " ").upper() if p is None else f"   {p.step}" for d, p in entries],
        fontsize=7,
    )
    for tick, (_, p) in zip(ax_g.get_yticklabels(), entries, strict=True):
        if p is None:
            tick.set_fontweight("bold")
    ax_g.set_ylim(-0.55, len(entries) - 0.45)
    ax_g.set_title("Cook schedule (bar label: chef · minutes)")
    style_time_axis(ax_g, schedule)
    serve_line(ax_g, schedule, pal)
    ax_g.set_xlabel("Time (PM)")
    fig.tight_layout(pad=MARGIN_PAD)
    return fig
