# /// script
# requires-python = ">=3.10"
# dependencies = ["matplotlib"]
# ///
"""Thanksgiving oven schedule. Run with:  uv run oven_schedule.py

Pass --bw for a black & white (printer-friendly) version.
Edit the ITEMS / SETPOINTS below and re-run; the script checks the oven never
holds more than 3 slots and writes oven_schedule.png.
"""
import argparse

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

MAX_SLOTS = 3


def t(hhmm: str) -> int:
    """'5:20' (PM) -> minutes since noon."""
    h, m = map(int, hhmm.split(":"))
    return (h - 12) * 60 + m if h >= 12 else (h + 12 - 12) * 60 + m


def label(mins: float) -> str:
    h = 12 + int(mins // 60)
    return f"{(h - 1) % 12 + 1}:{int(mins % 60):02d}"


# name, slots, [(start, end, temp_F), ...], color
ITEMS = [
    ("Oven preheat", 0, [(t("2:50"), t("3:20"), 400)], "#9fb6cd"),
    ("Pie", 1, [(t("3:20"), t("3:45"), 400), (t("3:45"), t("4:30"), 375)], "#e8a33d"),
    ("Veggies", 1, [(t("3:20"), t("3:45"), 400), (t("3:45"), t("4:20"), 375)], "#6aa84f"),
    ("Mac & cheese", 1, [(t("4:15"), t("4:45"), 350)], "#f1c232"),
    ("Biscuits", 1, [(t("4:30"), t("4:45"), 350)], "#b48a5a"),
    ("Ham", 2, [(t("4:45"), t("6:45"), 275)], "#c0504d"),
    ("Mac (reheat)", 1, [(t("6:15"), t("6:45"), 275)], "#f6dc7e"),
    ("Veggies (reheat)", 1, [(t("6:45"), t("7:00"), 350)], "#93c47d"),
    ("Biscuits (reheat)", 1, [(t("6:45"), t("7:00"), 350)], "#d2b48c"),
    ("Pie (reheat)", 1, [(t("6:45"), t("7:00"), 350)], "#f0c27a"),
]

# Oven dial: (time, temp). Linear ramps between points (old gas oven = slow).
# Steps down until the ham, then climbs back to 350 for reheating. Preheat starts 2:50.
SETPOINTS = [
    (t("2:50"), 70),  # cold oven; 30 min preheat
    (t("3:20"), 400),
    (t("3:45"), 400),
    (t("3:50"), 375),
    (t("4:10"), 375),
    (t("4:20"), 350),  # mac/biscuits
    (t("4:35"), 350),
    (t("5:00"), 275),  # slow drop; ham goes in at 4:45 while oven is still coming down
    (t("6:20"), 275),
    (t("6:45"), 350),  # climb back up for the final reheat; ham is out at 6:45
    (t("7:00"), 350),
]


def check_slots():
    events = sorted({s for _, _, segs, _ in ITEMS for s, _, _ in segs})
    worst = 0
    for ev in events:
        used = sum(
            sl for _, sl, segs, _ in ITEMS if segs[0][0] <= ev < segs[-1][1]
        )
        worst = max(worst, used)
        assert used <= MAX_SLOTS, f"{used} slots in use at {label(ev)}"
    print(f"Max slots in use: {worst}/{MAX_SLOTS}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bw", action="store_true", help="grayscale output for printing")
    bw = ap.parse_args().bw
    check_slots()
    fig, (ax_t, ax_g) = plt.subplots(
        2, 1, figsize=(11, 8.5), sharex=True, gridspec_kw={"height_ratios": [1, 2]}  # US Letter
    )

    xs, ys = zip(*SETPOINTS)
    ax_t.plot(xs, ys, color="black", lw=2)
    ax_t.set_ylabel("Oven dial (°F)")
    ax_t.set_title("Oven temperature (down for baking, back up to 350 for reheat)")
    for i, (x, y) in enumerate(SETPOINTS):
        if i and y == SETPOINTS[i - 1][1]:
            continue  # label each level once, where it is reached
        ax_t.annotate(f"{y}°", (x, y), textcoords="offset points", xytext=(8, 5), ha="left", fontsize=8)
    ax_t.set_ylim(50, 430)
    ax_t.grid(alpha=0.3)

    # light grays (alternating) so black label text stays readable when printed
    grays = ["#ffffff", "#d9d9d9"] * len(ITEMS)
    for i, (name, slots, segs, color) in enumerate(reversed(ITEMS)):
        for s, e, temp in segs:
            ax_g.barh(i, e - s, left=s, color=grays[i] if bw else color, edgecolor="black", height=0.9)
            txt = f"{temp}° · {e - s}m"
            if e - s >= 25:  # fits inside the bar
                ax_g.text((s + e) / 2, i, txt, ha="center", va="center", fontsize=9)
            else:  # too narrow: put the label just left of the bar
                ax_g.text(s - 1.5, i, txt, ha="right", va="center", fontsize=9)
    ax_g.set_ylim(-0.55, len(ITEMS) - 0.45)
    ax_g.set_yticks(range(len(ITEMS)))
    ax_g.set_yticklabels([f"{n} ({sl} slot{'s' if sl != 1 else ''})" if sl else n for n, sl, _, _ in reversed(ITEMS)])
    ax_g.set_title("Cook schedule (max 3 slots; ham = 2)")
    ax_g.grid(axis="x", alpha=0.3)

    lo, hi = SETPOINTS[0][0], t("7:00")
    ticks = list(range(lo // 30 * 30, hi + 1, 30))
    ax_g.set_xticks(ticks)
    ax_g.set_xticklabels([label(x) for x in ticks], rotation=45)
    ax_g.axvline(hi, color="black" if bw else "red", ls="--")
    ax_g.set_xlim(lo - 5, hi + 10)
    ax_g.set_xlabel("Time (PM)")

    fig.tight_layout(pad=2.5)  # ~0.35in margin so printers do not clip
    stem = "oven_schedule_bw" if bw else "oven_schedule"
    fig.savefig(f"{stem}.png", dpi=200)
    fig.savefig(f"{stem}.pdf")  # exactly 11 x 8.5 in
    print(f"Wrote {stem}.png and {stem}.pdf")

    print("\nTimeline:")
    rows = []
    for name, _, segs, _ in ITEMS:
        for s, e, temp in segs:
            rows.append((s, f"{label(s)}-{label(e)}  {name} @ {temp}°F"))
    for _, r in sorted(rows):
        print(" ", r)


if __name__ == "__main__":
    main()
