from dataclasses import replace

import pytest

from feast.metrics import schedule_metrics
from feast.solver import Infeasible, solve
from feast.verify import assert_valid, verify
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
    # the window holds once the settle period (10 min by default) is over
    assert temp_at(s, by["hot"].start + 10) == 400 and temp_at(s, by["cool"].start + 10) == 250


def test_overlapping_ranges_can_share_the_oven():
    p = problem(
        {"d": {"a": oven_step(350, 400), "b": oven_step(375, 425)}},
        oven=OVEN,
        start="18:00",
        serve="19:00",
    )
    s = solve(p)
    by = {x.step: x for x in s.placements}
    t = temp_at(s, by["a"].start + 10)
    assert 350 <= t <= 400 and 375 <= temp_at(s, by["b"].start + 10) <= 425


def test_preheat_ramp_is_respected():
    # 70F -> 400F at 10F/min = 50F per 5-min tick: dial hits 400 on the 7th tick (30 min in)
    step = {"d": {"a": oven_step(400, 400, dur=15)}}
    strict = {**OVEN, "settle": 0}  # the dial must be right from the first minute
    with pytest.raises(Infeasible):  # 35 min total: not enough for preheat + 15 min bake
        solve(problem(step, oven=strict, start="18:25", serve="19:00"))
    s = solve(problem(step, oven=strict, start="18:10", serve="19:00"))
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


def test_a_step_may_start_while_the_oven_is_still_heating_up():
    # 400F needs ~33 min of preheating; a 30 min step cannot fit in a 50 min horizon unless it
    # is allowed to go in before the dial arrives
    steps = {"d": {"roast": oven_step(400, 400)}}
    strict = problem(steps, oven={**OVEN, "settle": 0}, start="17:00", serve="17:50")
    with pytest.raises(Infeasible):
        solve(strict)
    relaxed = problem(steps, oven={**OVEN, "settle": 20}, start="17:00", serve="17:50")
    s = solve(relaxed)
    assert_valid(relaxed, s)
    roast = s.placements[0]
    assert temp_at(s, roast.start) < 400 and temp_at(s, roast.start + 20) == 400


def test_a_per_step_settle_overrides_the_ovens():
    steps = {"d": {"roast": {**oven_step(400, 400), "oven": {"temp": [400, 400], "settle": 0}}}}
    p = problem(steps, oven={**OVEN, "settle": 20}, start="17:00", serve="17:50")
    with pytest.raises(Infeasible):
        solve(p)


def test_dial_moves_at_full_rate_then_holds_never_glides():
    steps = {"d": {"hot": oven_step(400, 400), "cool": oven_step(250, 250)}}
    p = problem(steps, oven=OVEN, start="14:00", serve="19:00")
    s = solve(p)
    temps = [t for _, t in s.oven_trajectory]
    deltas = [b - a for a, b in zip([OVEN["ambient"], *temps], temps, strict=False)]
    up, down = OVEN["ramp"]["up"] * s.tick, OVEN["ramp"]["down"] * s.tick
    for d, nxt in zip(deltas, deltas[1:], strict=False):
        if d not in (0, up, -down):  # a partial step is the landing: the dial then holds
            assert nxt == 0, deltas


def test_each_separate_adjustment_is_counted_and_costs():
    steps = {"d": {"hot": oven_step(400, 400)}}
    p = problem(steps, oven=OVEN, start="14:00", serve="19:00")
    s = solve(p)
    assert schedule_metrics(p, s).temp_changes == 1  # one warm-up, no fiddling
    assert s.objective["temp_change"] == p.weights.temp_change


def test_dial_never_peaks_instantaneously():
    # a 400F step and a 250F step would tempt the solver to touch 400 and leave at once
    steps = {"d": {"hot": oven_step(400, 400, dur=10), "cool": oven_step(250, 250, dur=10)}}
    p = problem(steps, oven={**OVEN, "min_hold": 20}, start="14:00", serve="19:00")
    s = solve(p)
    assert_valid(p, s)  # the verifier checks the minimum dwell
    temps = [t for _, t in s.oven_trajectory]
    deltas = [b - a for a, b in zip([OVEN["ambient"], *temps], temps, strict=False)]
    moves = [i for i, d in enumerate(deltas) if d]
    for a, b in zip(moves, moves[1:], strict=False):
        assert b - a == 1 or (b - a - 1) * s.tick >= 20, deltas
        assert not (b - a == 1 and deltas[a] * deltas[b] < 0), deltas  # no instant flip


def test_verifier_rejects_a_short_plateau():
    p = problem({"d": {"a": oven_step(250, 400)}}, oven=OVEN, start="14:00", serve="19:00")
    s = solve(p)
    ticks = len(s.oven_trajectory) - 1
    # up to 120, hold one tick, up again: a 5 minute plateau where 15 are required
    fake = [(s.oven_trajectory[i][0], 70) for i in range(ticks)]
    fake[1:] = [(fake[i][0], v) for i, v in enumerate([120, 120, 170] + [170] * (ticks - 4), 1)]
    bad = replace(s, oven_trajectory=[*fake, (s.oven_trajectory[-1][0], 170)])
    assert any("held only" in e for e in verify(p, bad))


def test_up_then_straight_down_is_rejected_by_the_verifier():
    p = problem({"d": {"a": oven_step(250, 400)}}, oven=OVEN, start="14:00", serve="19:00")
    s = solve(p)
    ticks = len(s.oven_trajectory) - 1
    vals = [120, 170, 150] + [150] * (ticks - 3)  # up, up, then down at once: a peak
    fake = [(s.oven_trajectory[i][0], v) for i, v in enumerate(vals)]
    bad = replace(s, oven_trajectory=[*fake, (s.oven_trajectory[-1][0], 150)])
    assert any("no plateau" in e for e in verify(p, bad))
