import pytest

from feast.solver import Infeasible, solve
from tests.helpers import problem

OVEN = {"slots": 3, "temp_range": [150, 500], "ambient": 70, "ramp": {"up": 10, "down": 4}}


def oven_step(lo, hi, dur=30, **kw):
    return {"duration": dur, "chef": "none", "oven": {"temp": [lo, hi]}, **kw}


def temp_at(s, minute):
    pts = s.oven_trajectory
    return next(t for (m, t), (m2, _) in zip(pts, pts[1:], strict=False) if m <= minute < m2)


def test_incompatible_temps_never_overlap():
    p = problem(
        {"d": {"hot": oven_step(400, 400), "cool": oven_step(250, 250)}},
        oven=OVEN,
        start="16:00",
        serve="19:00",
    )
    s = solve(p)
    by = {x.step: x for x in s.placements}
    assert by["hot"].end <= by["cool"].start or by["cool"].end <= by["hot"].start
    assert temp_at(s, by["hot"].start) == 400 and temp_at(s, by["cool"].start) == 250


def test_overlapping_ranges_can_share_the_oven():
    p = problem(
        {"d": {"a": oven_step(350, 400), "b": oven_step(375, 425)}},
        oven=OVEN,
        start="18:00",
        serve="19:00",
    )
    s = solve(p)
    by = {x.step: x for x in s.placements}
    t = temp_at(s, by["a"].start)
    assert 350 <= t <= 400 and 375 <= temp_at(s, by["b"].start) <= 425


def test_preheat_ramp_is_respected():
    # 70F -> 400F at 10F/min = 50F per 5-min tick: dial hits 400 on the 7th tick (30 min in)
    step = {"d": {"a": oven_step(400, 400, dur=15)}}
    with pytest.raises(Infeasible):  # 35 min total: not enough for preheat + 15 min bake
        solve(problem(step, oven=OVEN, start="18:25", serve="19:00"))
    s = solve(problem(step, oven=OVEN, start="18:10", serve="19:00"))
    assert s.placements[0].start >= 18 * 60 + 10 + 30
    assert s.oven_trajectory[0] == (18 * 60 + 10, s.oven_trajectory[0][1])


def test_oven_profile_avoids_needless_reversals():
    # cooler item can go first or last; either way the dial should not zig-zag
    p = problem(
        {"d": {"hot": oven_step(400, 400), "mid": oven_step(300, 300), "low": oven_step(250, 250)}},
        oven=OVEN,
        start="15:00",
        serve="19:00",
    )
    s = solve(p)
    temps = [t for _, t in s.oven_trajectory]
    moves = [b - a for a, b in zip(temps, temps[1:], strict=False) if b != a]
    flips = sum(1 for a, b in zip(moves, moves[1:], strict=False) if a * b < 0)
    assert flips <= 1  # up to the peak, then down (or monotone)
