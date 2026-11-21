"""Plain-text, per-chef to-do list ordered by time."""

from __future__ import annotations

from feast.schedule import Schedule, fmt_clock


def checklist(schedule: Schedule) -> str:
    lines = [f"{schedule.name} - serve at {fmt_clock(schedule.serve_at)}", ""]
    if schedule.oven_trajectory:
        lines += ["OVEN"]
        last = schedule.oven_trajectory[0][1]  # cold oven at the start: nothing to set
        for (m0, t0), (_, t1) in zip(
            schedule.oven_trajectory, schedule.oven_trajectory[1:], strict=False
        ):
            if t0 != last and t1 == t0:
                lines.append(f"  {fmt_clock(m0)}  set dial to {t0}°F")
                last = t0
        lines.append("")
    for chef in schedule.chefs():
        lines.append(chef.upper())
        events: list[tuple[int, str]] = []
        for p in schedule.placements:
            where = f" [{p.burner} burner]" if p.burner else ""
            blocks = p.staffed_blocks(schedule.tick)
            mine = [(s, e) for s, e, c in blocks if c == chef]
            if not mine:
                continue
            if p.attention.value == "start_end":
                if blocks[0][2] == chef:
                    events.append(
                        (blocks[0][0], f"start {p.label}{where} (until {fmt_clock(p.end)})")
                    )
                if len(blocks) == 2 and blocks[1][2] == chef:
                    events.append((blocks[1][0], f"finish {p.label}"))
            else:
                events.append((p.start, f"{p.label}{where} ({p.duration} min)"))
        lines += [f"  {fmt_clock(m)}  {text}" for m, text in sorted(events)]
        lines.append("")
    if schedule.skipped_optional:
        lines.append("Skipped (not needed): " + ", ".join(schedule.skipped_optional))
    return "\n".join(lines)
