"""Every library item must be usable: parses, composes, solves, and verifies."""

from pathlib import Path

import pytest
import yaml

from feast.solver import solve
from feast.spec import ProblemError, load_problem
from feast.spec.compose import KINDS, available
from feast.verify import assert_valid

ROOT = Path(__file__).parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "library"  # hand-written reference dishes
ROOTS = [ROOT / "library", FIXTURES]  # not library/imported: those are per-user
DISHES = available(ROOTS, "dish")
KITCHENS = available(ROOTS, "kitchen")
CHEFS = available(ROOTS, "chef")


def meal(tmp_path, *, kitchen, chefs, dishes, start="12:00", serve="19:00"):
    path = tmp_path / "m.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "serve_at": serve,
                "earliest_start": start,
                "kitchen": kitchen,
                "chefs": chefs,
                "dishes": dishes,
                "chef_planning": "after",
            }
        )
    )
    return load_problem(path, library=ROOT / "library")


def test_library_is_populated():
    assert len(DISHES) >= 5 and len(KITCHENS) >= 4 and len(CHEFS) >= 6
    assert set(KINDS) == {"kitchen", "chef", "dish"}


@pytest.mark.parametrize("dish", DISHES)
def test_each_dish_solves_alone_in_the_home_kitchen(tmp_path, dish):
    p = meal(tmp_path, kitchen="home", chefs=["owen", "selina"], dishes=[dish])
    s = solve(p, time_limit=10)
    assert_valid(p, s)


@pytest.mark.parametrize("kitchen", KITCHENS)
def test_each_kitchen_can_make_something(tmp_path, kitchen):
    p = meal(tmp_path, kitchen=kitchen, chefs=["jordan"], dishes=["biscuits", "pie"])
    assert_valid(p, solve(p, time_limit=10))


@pytest.mark.parametrize("chef", CHEFS)
def test_each_chef_loads(tmp_path, chef):
    p = meal(tmp_path, kitchen="home", chefs=[chef], dishes=["veggies"])
    assert p.kitchen.chefs[0].name


def test_incompatible_kitchen_dish_pair_is_a_clear_error(tmp_path):
    # the toaster-oven studio tops out at 450F; this dish needs 500F
    hot = {"steps": {"blast": {"duration": 10, "oven": {"temp": [475, 500]}}}}
    with pytest.raises(ProblemError, match="blast|450|temp"):
        meal(tmp_path, kitchen="studio", chefs=["jordan"], dishes=[{"pizza": hot}])
