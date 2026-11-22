"""The rice cooker is a kitchen resource; the *_rice_cooker dishes (from the manual) use it."""

from pathlib import Path

import pytest

from feast.catalog import list_dishes, search
from feast.lint import lint_dish
from feast.solver import solve
from feast.spec import ProblemError, load_problem
from feast.spec.compose import library_roots
from feast.verify import assert_valid

ROOT = Path(__file__).parent.parent
LIB = ROOT / "library"
ROOTS = [LIB]  # tracked dishes only (the cooker dishes are hand-written, so they are tracked)
COOKER = sorted(p.stem for p in (LIB / "dishes").glob("*_rice_cooker*.yaml"))


def meal(tmp_path, dishes, **extra):
    f = tmp_path / "m.yaml"
    body = "".join(f"{k}: {v}\n" for k, v in extra.items())
    f.write_text(f"{body}dishes: [{', '.join(dishes)}]\n")
    return load_problem(f, LIB, overrides={"earliest_start": "15:00", "serve_at": "21:00"})


def test_there_are_cooker_dishes_for_the_manuals_menus():
    assert len(COOKER) >= 20
    for name in ("white_rice_rice_cooker", "brown_rice_rice_cooker", "quick_white_rice_rice_cooker",
                 "white_rice_porridge_rice_cooker", "sponge_cake_rice_cooker"):  # fmt: skip
        assert name in COOKER


@pytest.mark.parametrize("dish", COOKER)
def test_each_cooker_dish_is_complete_and_schedulable(dish):
    assert lint_dish(dish, ROOTS) == []


def test_durations_come_from_the_manual(tmp_path):
    p = meal(
        tmp_path,
        ["white_rice_rice_cooker", "brown_rice_rice_cooker", "quick_white_rice_rice_cooker"],
    )
    cook = {n: d.steps["cook"].duration for n, d in p.dishes.items()}
    assert cook["white_rice_rice_cooker"] == (45, 60)  # White/Sushi menu: 45 min - 1 hour
    assert cook["brown_rice_rice_cooker"] == (85, 110)  # Brown: 1 h 25 - 1 h 50
    assert cook["quick_white_rice_rice_cooker"] == (30, 45)


def test_only_one_dish_uses_the_cooker_at_a_time(tmp_path):
    # four rice dishes that all keep warm: they must take turns in the one pot
    dishes = ["white_rice_rice_cooker", "brown_rice_rice_cooker", "sushi_rice_rice_cooker_seasoned",
              "white_rice_porridge_rice_cooker"]  # fmt: skip
    p = meal(tmp_path, dishes)
    s = solve(p, time_limit=15)
    assert_valid(p, s)
    runs = sorted(
        (x.start, x.end) for x in s.placements if ("Rice Cooker", "rice_cooker") in x.lanes
    )
    assert len(runs) == 4
    for (_, e1), (s2, _) in zip(runs, runs[1:], strict=False):
        assert e1 <= s2  # a single pot: no overlap


def test_rice_stays_warm_so_it_can_be_made_early(tmp_path):
    p = meal(tmp_path, ["white_rice_rice_cooker"], name="x")
    assert p.dishes["white_rice_rice_cooker"].hot_hold == 720
    cook = p.dishes["white_rice_rice_cooker"].steps["cook"]
    assert cook.heats and cook.chef.value == "none" and cook.uses == {"rice_cooker": 1}


def test_other_kitchens_without_a_cooker_get_a_clear_error(tmp_path):
    f = tmp_path / "m.yaml"
    f.write_text("kitchen: apartment\nchefs: [owen]\nserve_at: '19:00'\nearliest_start: '15:00'\n"
                 "dishes: [white_rice_rice_cooker]\n")  # fmt: skip
    with pytest.raises(ProblemError, match="no 'rice_cooker'.*pools"):
        load_problem(f, LIB)


def test_uses_rice_cooker_is_a_search_facet():
    infos = list_dishes(ROOTS)
    found = {i.name for i in search(infos, "uses:rice-cooker")}
    assert found == set(COOKER)
    assert "steamed_broccoli_rice_cooker" in {
        i.name for i in search(infos, "uses:rice-cooker role:vegetable")
    }
    assert library_roots(LIB / "x.yaml")  # roots resolve
