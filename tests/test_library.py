"""Every library item must be usable: parses, composes, solves, and verifies."""

from pathlib import Path

import pytest
import yaml

from feast.solver import solve
from feast.spec import ProblemError, load_problem
from feast.spec.compose import KINDS, available, library_roots
from feast.verify import assert_valid

ROOT = Path(__file__).parent.parent
ROOTS = library_roots(ROOT / "meals" / "x.yaml")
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
    assert len(DISHES) >= 20 and len(KITCHENS) >= 4 and len(CHEFS) >= 6
    assert set(KINDS) == {"kitchen", "chef", "dish"}


@pytest.mark.parametrize("dish", DISHES)
def test_each_dish_solves_alone_in_the_home_kitchen(tmp_path, dish):
    p = meal(tmp_path, kitchen="home", chefs=["owen", "selina"], dishes=[dish])
    s = solve(p, time_limit=10)
    assert_valid(p, s)


@pytest.mark.parametrize("kitchen", KITCHENS)
def test_each_kitchen_can_make_something(tmp_path, kitchen):
    p = meal(tmp_path, kitchen=kitchen, chefs=["jordan"], dishes=["salad", "cornbread"])
    assert_valid(p, solve(p, time_limit=10))


@pytest.mark.parametrize("chef", CHEFS)
def test_each_chef_loads(tmp_path, chef):
    p = meal(tmp_path, kitchen="home", chefs=[chef], dishes=["salad"])
    assert p.kitchen.chefs[0].name


def test_incompatible_kitchen_dish_pair_is_a_clear_error(tmp_path):
    # the toaster-oven studio tops out at 450F; sweet potatoes need the broiler/500F
    with pytest.raises(ProblemError, match="sweet_potatoes|broil"):
        meal(tmp_path, kitchen="studio", chefs=["jordan"], dishes=["sweet_potatoes"])
