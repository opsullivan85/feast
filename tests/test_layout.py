from feast.solver import solve
from tests.helpers import problem

OVEN = {"slots": 3, "ambient": 300}


def lanes(s, group):
    return {p.label: [ln for g, ln in p.lanes if g == group] for p in s.placements}


def test_two_slot_item_gets_adjacent_racks_and_nothing_overlaps():
    steps = {
        "ham": {"duration": 60, "chef": "none", "oven": {"slots": 2, "temp": [300, 300]}},
        "a": {"duration": 30, "chef": "none", "oven": {"temp": [300, 300]}},
        "b": {"duration": 45, "chef": "none", "oven": {"temp": [300, 300]}},
    }
    s = solve(problem({"d": steps}, oven=OVEN, start="17:00", serve="19:00"))
    racks = lanes(s, "Oven")
    assert len(racks["d: ham"]) == 2
    nums = sorted(int(r.split()[1]) for r in racks["d: ham"])
    assert nums[1] - nums[0] == 1
    for p in s.placements:
        for q in s.placements:
            if p is not q and p.start < q.end and q.start < p.end:
                assert not set(p.lanes) & set(q.lanes), (p.label, q.label)


def test_layout_lists_every_lane_even_unused():
    s = solve(
        problem(
            {"d": {"x": {"duration": 30, "burner": "small", "chef": "none"}}},
            burners=[{"name": "L", "size": "large"}, {"name": "S", "size": "small"}],
            pools={"broiler": 1},
        )
    )
    groups = dict(s.layout)
    assert groups["Burners"] == ("L (large)", "S (small)")
    assert groups["Broiler"] == ("broiler",)
    assert lanes(s, "Burners")["d: x"] == ["S (small)"]


def test_dial_during_reports_range():
    s = solve(
        problem(
            {"d": {"x": {"duration": 30, "chef": "none", "oven": {"temp": [300, 300]}}}},
            oven=OVEN,
            start="18:00",
            serve="19:00",
        )
    )
    p = s.placements[0]
    assert s.dial_during(p.start, p.end) == (300, 300)
