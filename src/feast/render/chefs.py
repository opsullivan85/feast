"""Page 2: one swim-lane per chef, showing when each is actually tied up."""

from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

from feast.render.common import (  # noqa: E402
    LETTER_LANDSCAPE,
    MARGIN_PAD,
    Palette,
    dishes_in_order,
    serve_line,
    style_time_axis,
)
from feast.schedule import Schedule  # noqa: E402

BAR_H = 0.3
LABEL_LEVELS = 4  # labels are staggered over this many heights so neighbours do not collide


def plot_chefs(schedule: Schedule, *, bw: bool = False) -> Figure:
    dishes = dishes_in_order(schedule)
    pal = Palette(dishes, bw=bw)
    chefs = schedule.chefs()
    fig, ax = plt.subplots(figsize=LETTER_LANDSCAPE)
    lanes = {c: i for i, c in enumerate(reversed(chefs))}
    blocks = sorted(
        ((s, e, c, p) for p in schedule.placements for s, e, c in p.staffed_blocks(schedule.tick)),
        key=lambda b: b[0],
    )
    count = dict.fromkeys(chefs, 0)
    for s, e, chef, p in blocks:
        y = lanes[chef]
        ax.barh(y, e - s, left=s, color=pal[p.dish], edgecolor=pal.edge, height=BAR_H)
        level = count[chef] % LABEL_LEVELS
        count[chef] += 1
        ly = y + BAR_H / 2 + 0.04 + level * 0.09
        ax.plot([(s + e) / 2] * 2, [y + BAR_H / 2, ly], color="gray", lw=0.5)
        ax.text((s + e) / 2, ly, p.step.replace("_", " "), ha="center", va="bottom", fontsize=7)
    ax.set_yticks(range(len(chefs)))
    ax.set_yticklabels(list(reversed(chefs)), fontsize=11)
    ax.set_ylim(-0.6, len(chefs) - 0.3)
    ax.set_title("Chef workload (bars = time a chef is actually tied up; gaps = free)")
    handles = [Rectangle((0, 0), 1, 1, fc=pal[d], ec=pal.edge) for d in dishes]
    ax.legend(handles, dishes, loc="upper center", ncol=6, fontsize=8, bbox_to_anchor=(0.5, -0.12))
    style_time_axis(ax, schedule)
    serve_line(ax, schedule, pal)
    fig.tight_layout(pad=MARGIN_PAD)
    return fig
