# /// script
# dependencies = ["matplotlib"]
# ///
"""The schedule figure for the feast page on owen-sullivan.com.

    uv run feast solve meals/friendsgiving.yaml --out out/friendsgiving
    uv run docs/website/make_figure.py out/friendsgiving/schedule.json docs/website/out

Draws the oven dial, what is in each oven rack and on each burner, and when each cook is busy,
on one time axis. Cooks are shown as "Cook 1", "Cook 2", ... in the order the meal lists them.
"""

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

ACCENT, MUTED, GRID = "#4b45d6", "#6b6b78", "#e4e4ea"
PALETTE = ["#e8a33d", "#5fa85a", "#4b45d6", "#b07c4f", "#cf4f4f", "#3d9bb5", "#8f5bb8"]


def clock(minute: float, _pos=None) -> str:
    h, m = divmod(int(minute), 60)
    return f"{(h - 1) % 12 + 1}:{m:02d}"


def pretty(name: str) -> str:
    return name.replace("_", " ").capitalize()


def main(schedule: Path, out: Path) -> None:
    s = json.loads(schedule.read_text())
    tick, t0, t1 = s["tick"], s["earliest_start"], s["serve_at"]
    dishes = list(dict.fromkeys(p["dish"] for p in s["placements"]))
    color = {d: PALETTE[i % len(PALETTE)] for i, d in enumerate(dishes)}
    cooks = list(dict.fromkeys(c for p in s["placements"] for c in p["block_chefs"] if c))
    cook_name = {c: f"Cook {i + 1}" for i, c in enumerate(cooks)}

    # Rows: one per oven rack / burner that is ever used, then one per cook.
    equip = [(group, lane) for group, lanes in s["layout"] for lane in lanes]
    used = {tuple(l) for p in s["placements"] for l in p["lanes"]}
    equip = [e for e in equip if e in used]
    rows = [f"{g.rstrip('s')} · {l.split(' (')[0]}" for g, l in equip] + [cook_name[c] for c in cooks]

    fig, (ax_t, ax) = plt.subplots(2, 1, figsize=(11, 6.2), sharex=True, gridspec_kw={"height_ratios": [1, 2.6], "hspace": 0.08})
    xs, ys = zip(*s["oven_trajectory"])
    ax_t.plot(xs, ys, color="#d9534f", lw=2.2)
    ax_t.fill_between(xs, ys, 60, color="#d9534f", alpha=0.08)
    ax_t.set_ylim(50, 430)
    ax_t.set_ylabel("oven °F", color=MUTED)

    def bar(row: int, start: float, end: float, dish: str, label: str = "") -> None:
        ax.barh(row, end - start, left=start, height=0.62, color=color[dish], edgecolor="white", lw=1)
        if label and end - start >= 22:
            ax.text((start + end) / 2, row, label, ha="center", va="center", fontsize=7.5, color="white", fontweight="bold")

    for p in s["placements"]:
        for lane in p["lanes"]:
            bar(equip.index(tuple(lane)), p["start"], p["end"], p["dish"], p["step"].replace("_", " "))
        # Cook rows: the whole step if hands-on, else the first and last tick.
        blocks = [(p["start"], p["end"])] if p["attention"] == "active" else (
            [(p["start"], p["start"] + tick), (p["end"] - tick, p["end"])] if p["attention"] == "start_end" else [])
        for (a, b), cook in zip(blocks, p["block_chefs"] or [p["chef"]] * len(blocks)):
            if cook:
                bar(len(equip) + cooks.index(cook), a, b, p["dish"], p["step"].replace("_", " "))

    ax.set_yticks(range(len(rows)), rows)
    ax.set_ylim(len(rows) - 0.4, -0.6)
    ax.axhline(len(equip) - 0.5, color=MUTED, lw=0.8)
    for a in (ax_t, ax):
        a.axvline(t1, color=ACCENT, ls="--", lw=1.2)
        a.grid(axis="x", color=GRID, lw=0.8)
        a.set_axisbelow(True)
        a.tick_params(colors=MUTED, labelsize=9, length=0)
        for side in a.spines.values():
            side.set_visible(False)
    ax_t.text(t1 - 2, 405, "dinner", ha="right", va="center", color=ACCENT, fontsize=9)
    ax.xaxis.set_major_formatter(clock)
    ax.set_xticks(range(t0, t1 + 1, 30))
    ax.set_xlim(t0 - 3, t1 + 3)
    fig.legend(handles=[Patch(color=color[d], label=pretty(d)) for d in dishes], loc="upper center", ncol=len(dishes),
               frameon=False, fontsize=9, bbox_to_anchor=(0.5, 0.995))
    out.mkdir(parents=True, exist_ok=True)
    fig.savefig(out / "schedule.png", dpi=170, bbox_inches="tight", facecolor="white")


if __name__ == "__main__":
    plt.rcParams["font.family"] = "DejaVu Sans"
    main(Path(sys.argv[1]), Path(sys.argv[2]))
