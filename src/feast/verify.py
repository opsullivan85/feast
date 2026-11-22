"""Independent re-check of a Schedule against its Problem.

Deliberately shares no code with the solver: if the CP-SAT model has a bug, this is
what catches it. Returns a list of human-readable violations (empty = valid).
"""

from __future__ import annotations

from feast.schedule import Schedule
from feast.spec.schema import Problem


def verify(problem: Problem, s: Schedule) -> list[str]:
    errs: list[str] = []
    k, tick = problem.kitchen, s.tick
    by = {(p.dish, p.step): p for p in s.placements}

    # --- every required step is present; nothing outside the window -------------------------
    for dn, dish in problem.dishes.items():
        for sn, spec in dish.steps.items():
            p = by.get((dn, sn))
            if p is None:
                if not spec.optional:
                    errs.append(f"{dn}.{sn}: required step missing")
                continue
            lo, hi = spec.duration
            if not (lo - tick < p.duration < hi + tick):  # tick rounding allows <1 tick slack
                errs.append(f"{p.label}: duration {p.duration} outside {spec.duration}")
            if p.start < s.earliest_start or p.end > s.serve_at:
                errs.append(f"{p.label}: outside [{s.earliest_start}, {s.serve_at}]")
            for e in spec.after:
                pred = by.get((dn, e.step))
                if pred is None:
                    errs.append(f"{p.label}: predecessor {e.step} missing")
                    continue
                gap = p.start - pred.end
                if gap < e.min_lag - 0 or (e.max_lag is not None and gap > e.max_lag + tick):
                    errs.append(
                        f"{p.label}: lag {gap} to {e.step} violates [{e.min_lag}, {e.max_lag}]"
                    )

    # --- resources at every tick -------------------------------------------------------------
    for t in range(s.earliest_start, s.serve_at, tick):
        live = [p for p in s.placements if p.start <= t < p.end]
        if k.oven and sum(p.oven_slots for p in live) > k.oven.slots:
            errs.append(f"{t}: oven slots exceeded")
        for pool, cap in k.pools.items():
            used = sum(problem.dishes[p.dish].steps[p.step].uses.get(pool, 0) for p in live)
            if used > cap:
                errs.append(f"{t}: pool {pool} exceeded")
        for b in k.burners:
            if sum(p.burner == b.name for p in live) > 1:
                errs.append(f"{t}: burner {b.name} double-booked")
        for c in {c for p in s.placements for c in p.block_chefs}:
            n = sum(
                1
                for p in s.placements
                for bs, be, bc in p.staffed_blocks(tick)
                if bc == c and bs <= t < be
            )
            if n > 1:
                errs.append(f"{t}: chef {c} double-booked")
        busy = sum(1 for p in s.placements for bs, be in p.chef_blocks(tick) if bs <= t < be)
        if busy > len(k.chefs):
            errs.append(f"{t}: {busy} chef-blocks but only {len(k.chefs)} chefs")

    for t in range(s.earliest_start, s.serve_at, tick):
        seen: set[tuple[str, str]] = set()
        for p in s.placements:
            if p.start <= t < p.end:
                for lane in p.lanes:
                    if lane in seen:
                        errs.append(f"{t}: {lane} holds two things at once")
                    seen.add(lane)

    # --- burner size, oven temperature windows ----------------------------------------------
    sized = {b.name: b.size for b in k.burners}
    for p in s.placements:
        need = problem.dishes[p.dish].steps[p.step].burner
        if need and (p.burner is None or sized[p.burner].rank < need.rank):
            errs.append(f"{p.label}: burner {p.burner} too small for {need.value}")
    if s.oven_trajectory and k.oven:
        errs += _check_oven(problem, s)

    # --- hot_hold -----------------------------------------------------------------------------
    for dn, dish in problem.dishes.items():
        if dish.hot_hold is None:
            continue
        ends = [p.end for p in s.by_dish(dn) if p.heat]
        if ends and s.serve_at - max(ends) > dish.hot_hold + tick:
            errs.append(f"{dn}: last heated {s.serve_at - max(ends)} min before serving")
    return errs


def _check_oven(problem: Problem, s: Schedule) -> list[str]:
    errs: list[str] = []
    oven = problem.kitchen.oven
    assert oven is not None
    traj = s.oven_trajectory  # dial at the *start* of each tick
    temp = {m: t for m, t in traj}
    prev = oven.ambient
    for m, t in traj[:-1]:
        d = t - prev
        if d > oven.ramp.up * s.tick + 5 or -d > oven.ramp.down * s.tick + 5:
            errs.append(f"{m}: dial moved {d}F in one tick, beyond ramp limits")
        prev = t
    deltas = [
        b - a
        for a, b in zip(
            [oven.ambient, *[t for _, t in traj[:-1]]], [t for _, t in traj[:-1]], strict=False
        )
    ]
    moves = [i for i, d in enumerate(deltas) if d]
    for a, b in zip(moves, moves[1:], strict=False):
        if b - a == 1 and deltas[a] * deltas[b] < 0:
            errs.append(
                f"dial reversed at {traj[b][0]} with no plateau (peak/dip at {traj[a][1]}F)"
            )
        held = (b - a - 1) * s.tick
        if 0 < held < oven.min_hold:  # held == 0 is one continuous move
            errs.append(f"dial held only {held} min at {traj[a][1]}F (minimum {oven.min_hold})")
    for p in s.placements:
        if p.oven_temp_range is None:
            continue
        lo, hi = p.oven_temp_range
        # the window holds once the settle period is over (and at least for the last tick)
        first = min(p.start + p.oven_settle, p.end - s.tick)
        for m in range(p.start, p.end, s.tick):
            if m not in temp:
                errs.append(f"{p.label}: runs outside the planning horizon (minute {m})")
                break
            if m >= first and not lo <= temp[m] <= hi:
                errs.append(f"{p.label}: dial {temp[m]} outside [{lo}, {hi}] at {m}")
    return errs


def assert_valid(problem: Problem, s: Schedule) -> None:
    errs = verify(problem, s)
    if errs:
        raise AssertionError("invalid schedule:\n" + "\n".join(errs))


__all__ = ["assert_valid", "verify"]
