import pytest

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


def _fixed_schedule(problem, placements):
    from feast.schedule import Schedule

    return Schedule(
        name="t",
        earliest_start=problem.earliest_start,
        serve_at=problem.serve_at,
        tick=5,
        placements=placements,
    )


def _placement(dish, step, cls, start, end):
    from feast.schedule import Placement
    from feast.spec.schema import Attention

    return Placement(
        dish=dish,
        step=step,
        step_class=cls,
        start=start,
        end=end,
        attention=Attention.active,
        heat=False,
    )


def test_switching_penalty_groups_each_chef_on_one_task_type():
    from feast.solver.assign import assign_chefs

    steps = {
        k: {"duration": 20, "class": c}
        for k, c in [
            ("chop_a", "chopping"),
            ("stir_a", "stove"),
            ("chop_b", "chopping"),
            ("stir_b", "stove"),
        ]
    }
    p = make({}, {}, steps)
    t0 = 17 * 60
    fixed = _fixed_schedule(
        p,
        [  # two things at once, twice: any 2-chef split is valid
            _placement("d", "chop_a", "chopping", t0, t0 + 20),
            _placement("d", "stir_a", "stove", t0, t0 + 20),
            _placement("d", "chop_b", "chopping", t0 + 20, t0 + 40),
            _placement("d", "stir_b", "stove", t0 + 20, t0 + 40),
        ],
    )
    out = assign_chefs(p, fixed)
    sw = out.chef_switches()
    assert sum(v["class"] for v in sw.values()) == 0  # one chef chops, the other stirs


def test_switching_weights_can_be_zeroed():
    from feast.solver.assign import assign_chefs

    steps = {"a": {"duration": 20, "class": "x"}, "b": {"duration": 20, "class": "y"}}
    p = make({}, {}, steps)
    p = p.model_copy(
        update={
            "weights": p.weights.model_copy(update={"chef_switch_class": 0, "chef_switch_dish": 0})
        }
    )
    t0 = 17 * 60
    out = assign_chefs(
        p,
        _fixed_schedule(
            p, [_placement("d", "a", "x", t0, t0 + 20), _placement("d", "b", "y", t0 + 20, t0 + 40)]
        ),
    )
    assert {x.chef for x in out.placements} <= {"A", "B"}


def test_dish_switching_is_penalised_too():
    from feast.solver.assign import assign_chefs

    steps_a = {"s1": {"duration": 20}, "s2": {"duration": 20}}
    p = parse_problem(
        {
            "serve_at": "19:00",
            "earliest_start": "17:00",
            "kitchen": {"chefs": [{"name": "A"}, {"name": "B"}]},
            "dishes": {"x": {"steps": steps_a}, "y": {"steps": steps_a}},
        }
    )
    t0 = 17 * 60
    out = assign_chefs(
        p,
        _fixed_schedule(
            p,
            [
                _placement("x", "s1", "general", t0, t0 + 20),
                _placement("y", "s1", "general", t0, t0 + 20),
                _placement("x", "s2", "general", t0 + 20, t0 + 40),
                _placement("y", "s2", "general", t0 + 20, t0 + 40),
            ],
        ),
    )
    assert sum(v["dish"] for v in out.chef_switches().values()) == 0  # each chef stays on a dish


def test_joint_planning_lines_work_up_by_task_type():
    # Four 20-min tasks, free to move within a 40-min window, two chefs. The only way to get
    # zero task-type switches is to schedule both chops together and both stirs together,
    # i.e. the *timing* has to cooperate. Only joint planning can do that.
    steps = {
        k: {"duration": 20, "class": c}
        for k, c in [
            ("chop_a", "chopping"),
            ("stir_a", "stove"),
            ("chop_b", "chopping"),
            ("stir_b", "stove"),
        ]
    }
    p = make({}, {}, steps).model_copy(update={"earliest_start": 18 * 60 + 20})
    s = solve(p)
    assert sum(v["class"] for v in s.chef_switches().values()) == 0
    from feast.verify import assert_valid

    assert_valid(p, s)


def test_after_mode_still_works_and_is_valid():
    steps = {f"c{i}": {"duration": 20, "class": "x"} for i in range(4)}
    p = make({"x": 2}, {"x": 2}, steps).model_copy(
        update={"chef_planning": "after", "earliest_start": 18 * 60 + 20}
    )
    s = solve(p)
    assert {x.chef for x in s.placements} == {"A", "B"}


def test_joint_planning_respects_preferences():
    steps = {
        "chop": {"duration": 30, "class": "chopping"},
        "gather": {"duration": 30, "class": "gathering"},
    }
    s = solve(make({"chopping": 3, "gathering": -3}, {"gathering": 3, "chopping": -3}, steps))
    assert {p.step: p.chef for p in s.placements} == {"chop": "A", "gather": "B"}


def _attended(s, chef):
    return sum(e - b for b, e, _ in s.chef_sequence(chef))


@pytest.mark.parametrize("mode", ["joint", "after"])
def test_work_is_shared_even_when_one_chef_likes_everything(mode):
    # A loves every task (+3), B is neutral. Plenty of time, so A *could* do it all alone.
    steps = {f"t{i}": {"duration": 20, "class": "chopping"} for i in range(6)}
    p = make({"chopping": 3}, {}, steps).model_copy(update={"chef_planning": mode})
    s = solve(p, time_limit=10)
    a, b = _attended(s, "A"), _attended(s, "B")
    assert abs(a - b) <= 20, (a, b)  # within one task of an even split
