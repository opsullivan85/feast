from pathlib import Path

import pytest
import yaml

from feast.spec import ProblemError, load_problem


def write(path: Path, data) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data))
    return path


@pytest.fixture
def lib(tmp_path):
    root = tmp_path / "library"
    write(
        root / "kitchens" / "home.yaml",
        {
            "oven": {"slots": 3},
            "burners": [{"name": "m", "size": "medium"}],
            "pools": {"broiler": 1},
        },
    )
    write(root / "chefs" / "owen.yaml", {"name": "Owen", "preferences": {"chopping": 2}})
    write(root / "chefs" / "selina.yaml", {"name": "Selina", "preferences": {"baking": 1}})
    write(
        root / "dishes" / "ham.yaml",
        {
            "hot_hold": 30,
            "steps": {"heat": {"duration": 60, "oven": {"temp": [250, 300]}, "chef": "start_end"}},
        },
    )
    write(root / "dishes" / "salad.yaml", {"steps": {"toss": {"duration": 10}}})
    return root


def meal(tmp_path, **kw):
    data = {
        "serve_at": "19:00",
        "earliest_start": "16:00",
        "kitchen": "home",
        "chefs": ["owen", "selina"],
        "dishes": ["ham", "salad"],
        **kw,
    }
    return write(tmp_path / "meals" / "m.yaml", data)


def test_small_meal_resolves_from_library(tmp_path, lib):
    p = load_problem(meal(tmp_path))
    assert [c.name for c in p.kitchen.chefs] == ["Owen", "Selina"]
    assert p.kitchen.oven.slots == 3 and p.kitchen.pools == {"broiler": 1}
    assert set(p.dishes) == {"ham", "salad"} and p.dishes["ham"].hot_hold == 30
    assert p.kitchen.chefs[0].preferences == {"chopping": 2}


def test_dish_override_merges_into_library_dish(tmp_path, lib):
    m = meal(tmp_path, dishes=[{"ham": {"hot_hold": 10}}, "salad"])
    p = load_problem(m)
    assert p.dishes["ham"].hot_hold == 10 and "heat" in p.dishes["ham"].steps


def test_from_overrides_kitchen_and_chef(tmp_path, lib):
    m = meal(
        tmp_path,
        kitchen={"from": "home", "oven": {"slots": 2}},
        chefs=[{"from": "selina", "preferences": {"baking": 5}}, "owen"],
    )
    p = load_problem(m)
    assert p.kitchen.oven.slots == 2 and p.kitchen.burners[0].name == "m"
    assert p.kitchen.chefs[0].name == "Selina" and p.kitchen.chefs[0].preferences == {"baking": 5}


def test_inline_everything_without_a_library(tmp_path):
    m = write(
        tmp_path / "x.yaml",
        {
            "serve_at": "19:00",
            "earliest_start": "17:00",
            "kitchen": {"oven": {"slots": 1}},
            "chefs": [{"name": "Solo"}],
            "dishes": {"d": {"steps": {"s": {"duration": 10}}}},
        },
    )
    assert load_problem(m).kitchen.chefs[0].name == "Solo"


def test_legacy_fully_inline_form_still_loads(tmp_path):
    m = write(
        tmp_path / "old.yaml",
        {
            "serve_at": "19:00",
            "earliest_start": "17:00",
            "kitchen": {"chefs": [{"name": "A"}]},
            "dishes": {"d": {"steps": {"s": {"duration": 10}}}},
        },
    )
    assert load_problem(m).kitchen.chefs[0].name == "A"


def test_unknown_reference_lists_whats_available(tmp_path, lib):
    with pytest.raises(ProblemError) as e:
        load_problem(meal(tmp_path, dishes=["ham", "souffle"]))
    assert "souffle" in str(e.value) and "ham" in str(e.value) and "salad" in str(e.value)


def test_explicit_library_argument(tmp_path, lib):
    elsewhere = tmp_path / "elsewhere"
    m = meal(elsewhere)  # no library next to it
    p = load_problem(m, library=lib)
    assert len(p.dishes) == 2


def test_duplicate_dish_and_chef_conflicts_are_errors(tmp_path, lib):
    with pytest.raises(ProblemError, match="twice"):
        load_problem(meal(tmp_path, dishes=["ham", "ham"]))
    with pytest.raises(ProblemError, match="duplicate chefs"):
        load_problem(meal(tmp_path, chefs=["owen", "owen"]))
    m = meal(tmp_path, kitchen={"from": "home", "chefs": [{"name": "X"}]})
    with pytest.raises(ProblemError, match="both"):
        load_problem(m)
