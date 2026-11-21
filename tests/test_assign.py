from feast.solver import solve
from feast.spec import parse_problem


def make(prefs_a, prefs_b, steps, chefs_extra=None):
    return parse_problem(
        {
            "serve_at": "19:00",
            "earliest_start": "17:00",
            "kitchen": {
                "chefs": [
                    {"name": "A", "preferences": prefs_a},
                    {"name": "B", "preferences": prefs_b},
                ]
            },
            "dishes": {"d": {"steps": steps}},
        }
    )


def test_chefs_get_their_preferred_classes():
    steps = {
        "chop": {"duration": 30, "class": "chopping"},
        "season": {"duration": 30, "class": "gathering"},
    }
    s = solve(make({"chopping": 2, "gathering": -1}, {"gathering": 2, "chopping": -1}, steps))
    by = {p.step: p.chef for p in s.placements}
    assert by == {"chop": "A", "season": "B"}


def test_preferences_never_cause_infeasibility_or_double_booking():
    # Both chefs love chopping, but only two chop at a time and there are 4 chops in 40 min.
    steps = {f"chop{i}": {"duration": 20, "class": "chopping"} for i in range(4)}
    p = make({"chopping": 5}, {"chopping": 5}, steps)
    p = p.model_copy(update={"earliest_start": 18 * 60 + 20})  # 40-min window
    s = solve(p)
    for chef in s.chefs():
        iv = sorted((x.start, x.end) for x in s.placements if x.chef == chef)
        assert all(a[1] <= b[0] for a, b in zip(iv, iv[1:], strict=False))
    assert {x.chef for x in s.placements} == {"A", "B"}


def test_start_end_steps_leave_chef_free_in_the_middle():
    steps = {
        "roast": {"duration": 60, "chef": "start_end", "class": "oven"},
        "t1": {"duration": 20},
        "t2": {"duration": 20},
    }
    p = parse_problem(
        {
            "serve_at": "19:00",
            "earliest_start": "18:00",
            "kitchen": {"chefs": [{"name": "A"}]},
            "dishes": {"d": {"steps": steps}},
        }
    )
    s = solve(p)
    assert all(x.chef == "A" for x in s.placements if x.attention != "none")
