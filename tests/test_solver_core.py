import pytest

from feast.solver import Infeasible, solve
from tests.helpers import problem


def starts(s):
    return {p.label: (p.start, p.end) for p in s.placements}


def test_precedence_and_lags():
    p = problem(
        {
            "d": {
                "a": {"duration": 20, "chef": "none"},
                "b": {
                    "duration": 10,
                    "chef": "none",
                    "after": [{"step": "a", "min_lag": 5, "max_lag": 5}],
                },
            }
        }
    )
    t = starts(solve(p))
    assert t["d: b"][0] == t["d: a"][1] + 5
    assert t["d: b"][1] <= 19 * 60


def test_oven_capacity_forces_sequencing():
    # three 30-min bakes, 2 slots each, oven of 3 slots: no two can overlap
    steps = {
        f"x{i}": {"duration": 30, "chef": "none", "oven": {"slots": 2, "temp": [150, 500]}}
        for i in range(3)
    }
    s = solve(problem({"d": steps}, oven={"slots": 3}))
    iv = sorted(starts(s).values())
    assert all(a[1] <= b[0] for a, b in zip(iv, iv[1:], strict=False))


def test_chef_capacity():
    steps = {f"c{i}": {"duration": 30} for i in range(3)}
    s = solve(problem({"d": steps}, chefs=2))
    at = lambda t: sum(p.start <= t < p.end for p in s.placements)  # noqa: E731
    assert max(at(t) for t in range(17 * 60, 19 * 60)) <= 2


def test_burner_size_and_assignment():
    p = problem(
        {
            "d": {
                "big1": {"duration": 30, "burner": "large", "chef": "none"},
                "big2": {"duration": 30, "burner": "large", "chef": "none"},
                "small": {"duration": 30, "burner": "small", "chef": "none"},
            }
        },
        burners=[{"name": "L", "size": "large"}, {"name": "S", "size": "small"}],
    )
    s = solve(p)
    by = {pl.step: pl for pl in s.placements}
    assert by["big1"].burner == "L" and by["big2"].burner == "L"
    assert by["small"].burner == "S"
    assert by["big1"].end <= by["big2"].start or by["big2"].end <= by["big1"].start


def test_pool_capacity():
    steps = {f"b{i}": {"duration": 30, "chef": "none", "uses": {"broiler": 1}} for i in range(2)}
    s = solve(problem({"d": steps}, pools={"broiler": 1}))
    a, b = sorted(starts(s).values())
    assert a[1] <= b[0]


def test_infeasible_raises():
    p = problem(
        {
            "d": {
                "a": {"duration": 90, "chef": "none"},
                "b": {"duration": 90, "chef": "none", "after": ["a"]},
            }
        }
    )
    with pytest.raises(Infeasible):
        solve(p)


def test_start_end_chef_frees_the_chef_in_the_middle():
    # one chef; a 60-min roast only needs them at the ends, so 2 other 20-min tasks fit inside
    p = problem(
        {
            "r": {"roast": {"duration": 60, "chef": "start_end", "oven": {"temp": [300, 400]}}},
            "t": {f"t{i}": {"duration": 20} for i in range(2)},
        },
        chefs=1,
        oven={"slots": 3, "ambient": 300},  # already hot: no preheat needed
        start="18:00",
        serve="19:00",
    )
    assert solve(p).status in ("OPTIMAL", "FEASIBLE")
