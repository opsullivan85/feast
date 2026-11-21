from feast.metrics import schedule_metrics
from feast.solver import solve
from tests.helpers import problem

OVEN = {"slots": 3, "ambient": 300}


def test_metrics_on_a_simple_two_chef_schedule():
    steps = {f"t{i}": {"duration": 20, "class": "x"} for i in range(4)}
    p = problem({"d": steps}, chefs=2, start="17:00", serve="19:00")
    s = solve(p)
    m = schedule_metrics(p, s)
    assert m.valid and m.n_chefs == 2 and m.n_steps == 4
    assert sum(m.chef_minutes.values()) == 80
    assert m.workload_skew is not None and 1.0 <= m.workload_skew <= 1.5
    assert m.idle_chefs == 0 and m.temp_reversals == 0 and m.class_switch_rate == 0


def test_single_chef_has_no_skew_and_hold_gap_counts_heating_only():
    p = problem(
        {
            "d": {
                "bake": {"duration": 30, "chef": "none", "oven": {"temp": [300, 300]}},
                "plate": {"duration": 5, "after": ["bake"]},
            }
        },
        chefs=1,
        oven=OVEN,
        start="17:00",
        serve="19:00",
    )
    m = schedule_metrics(p, solve(p))
    assert m.workload_skew is None and m.idle_chefs == 0
    assert 0 <= m.max_hold_gap <= 120 and m.reheat_options == 0


def test_reversals_counted():
    from dataclasses import replace

    p = problem({"d": {"a": {"duration": 10}}}, start="17:00", serve="19:00")
    s = replace(solve(p), oven_trajectory=[(0, 70), (5, 300), (10, 200), (15, 350), (20, 350)])
    m = schedule_metrics(p, s)
    assert m.temp_reversals == 2 and m.temp_travel == 230 + 100 + 150
