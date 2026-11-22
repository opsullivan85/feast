"""Page 3: the state of every physical resource over time.

Oven dial on top, then one lane per oven rack, burner and pool unit, with what occupies it.
"""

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
    draw_oven_dial,
    serve_line,
    style_time_axis,
)
from feast.schedule import Placement, Schedule  # noqa: E402

FONT = 7
GROUP_GAP = 0.7  # blank rows between resource groups


def plot_resources(schedule: Schedule, *, bw: bool = False) -> Figure:
    dishes = dishes_in_order(schedule)
    pal = Palette(dishes, bw=bw)
    has_dial = bool(schedule.oven_trajectory)
    fig, axes = plt.subplots(
        2 if has_dial else 1,
        1,
        figsize=LETTER_LANDSCAPE,
        sharex=True,
        squeeze=False,
        gridspec_kw={"height_ratios": [1, 3]} if has_dial else None,
    )
    ax = axes[-1][0]
    if has_dial:
        draw_oven_dial(axes[0][0], schedule)

    # y position for each (group, lane), top to bottom, with a gap between groups
    ypos: dict[tuple[str, str], float] = {}
    group_y: dict[str, tuple[float, float]] = {}
    y = 0.0
    for group, lanes in reversed(schedule.layout):  # reversed: first group ends up on top
        top = y
        for lane in reversed(lanes):
            ypos[(group, lane)] = y
            y += 1
        group_y[group] = (top, y - 1)
        y += GROUP_GAP

    span = schedule.serve_at - schedule.earliest_start + 15
    for p in schedule.placements:
        for key in p.lanes:
            _bar(ax, p, ypos[key], key[0], pal, schedule, span)

    for yy in ypos.values():
        ax.axhline(yy, color="lightgray", lw=0.4, zorder=0)
    ax.set_yticks(list(ypos.values()))
    ax.set_yticklabels([_lane_label(g, ln) for (g, ln) in ypos], fontsize=8)
    ax.set_ylim(-0.6, y - GROUP_GAP - 0.4)
    ax.set_title("Resource timeline: what is in each oven rack, on each burner, under the broiler")
    handles = [pal.swatch(d) for d in dishes]
    ax.legend(handles, dishes, loc="upper center", ncol=6, fontsize=8, bbox_to_anchor=(0.5, -0.1))
    style_time_axis(ax, schedule)
    serve_line(ax, schedule, pal)
    fig.tight_layout(pad=MARGIN_PAD)
    return fig


def _lane_label(group: str, lane: str) -> str:
    if group.lower() == lane.lower():
        return group  # e.g. a single "broiler" lane in the "Broiler" group
    if group == "Burners":
        return f"Burner {lane}"
    return f"{group} · {lane}"


def _bar(
    ax: Axes, p: Placement, y: float, group: str, pal: Palette, s: Schedule, span: int
) -> None:
    ax.barh(y, p.duration, left=p.start, height=0.85, **pal.style(p.dish))
    temp = ""
    if group == "Oven":
        dial = s.dial_during(p.start, p.end)
        if dial:
            lo, hi = dial
            temp = f"{lo}°" if lo == hi else f"{lo}-{hi}°"
    dish, step = p.dish.replace("_", " "), p.step.replace("_", " ")
    t = f"  {temp}" if temp else ""
    # Try progressively more compact labels until one fits inside the bar.
    candidates = [
        (f"{dish}: {step}{t}", FONT),  # one line, everything
        (f"{dish}\n{step}{t}", FONT),  # dish over step (+ temperature)
        (f"{dish}\n{step}", FONT - 1),
        (step + t, FONT),
        (step, FONT - 1.5),
    ]
    for text, fs in candidates:
        widest = max(len(line) for line in text.split("\n"))
        # rough text width in minutes: ~0.27 chars per point of font, scaled to the page
        if widest * fs * 0.27 * span / 300 <= p.duration:
            ax.text(
                p.start + p.duration / 2,
                y,
                text,
                ha="center",
                va="center",
                fontsize=fs,
                linespacing=0.95,
                bbox=pal.label_box,
            )
            return
    # too narrow even for small text: label beside the bar, on whichever side has room
    text = f"{dish}: {step}{t}"
    width = len(text) * (FONT - 1) * 0.27 * span / 300  # same rough width estimate as above
    if p.start - 1.5 - width >= s.earliest_start - 5:
        ax.text(
            p.start - 1.5, y, text, ha="right", va="center", fontsize=FONT - 1, bbox=pal.label_box
        )
    else:  # it would run into the lane names on the left
        ax.text(p.end + 1.5, y, text, ha="left", va="center", fontsize=FONT - 1, bbox=pal.label_box)
