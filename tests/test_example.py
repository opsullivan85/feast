from pathlib import Path

import pytest

from feast.render import checklist, plot_chefs, plot_gantt, plot_resources
from feast.solver import solve
from feast.spec import load_problem
from feast.verify import assert_valid

EXAMPLE = Path(__file__).parent / "fixtures" / "meals" / "friendsgiving.yaml"


@pytest.fixture(scope="module")
def solved():
    problem = load_problem(EXAMPLE)
    return problem, solve(problem, time_limit=15)


def test_friendsgiving_schedule_is_valid(solved):
    problem, schedule = solved
    assert schedule.status in ("OPTIMAL", "FEASIBLE")
    assert_valid(problem, schedule)


def test_friendsgiving_everything_done_by_serve_time(solved):
    problem, schedule = solved
    assert max(p.end for p in schedule.placements) <= problem.serve_at


def test_renderers_smoke(solved):
    _, schedule = solved
    for bw in (False, True):
        assert plot_gantt(schedule, bw=bw)
        assert plot_chefs(schedule, bw=bw)
        assert plot_resources(schedule, bw=bw)
    text = checklist(schedule)
    assert "OVEN" in text
    assert all(chef.upper() in text for chef in schedule.chefs())  # names come from the YAML


def test_json_roundtrip_is_valid_json(solved):
    import json

    assert json.loads(solved[1].to_json())["name"] == "Friendsgiving 2026"


def test_verifier_catches_tampering(solved):
    from dataclasses import replace

    problem, schedule = solved
    # pull the ham's heating step back 2 hours: breaks its predecessor lag and the oven dial
    bad = [
        replace(p, start=p.start - 120, end=p.end - 120)
        if (p.dish, p.step) == ("ham", "heat")
        else p
        for p in schedule.placements
    ]
    errs = __import__("feast.verify", fromlist=["verify"]).verify(
        problem, replace(schedule, placements=bad)
    )
    assert any("ham: heat" in e for e in errs)


def test_bw_palette_gives_every_dish_a_distinct_look():
    from feast.render.common import Palette

    dishes = [f"d{i}" for i in range(8)]
    pal = Palette(dishes, bw=True)
    looks = {(pal.style(d)["facecolor"], pal.style(d)["hatch"]) for d in dishes}
    assert len(looks) == len(dishes)
    assert Palette(dishes).label_box is None and Palette(dishes, bw=True).label_box
