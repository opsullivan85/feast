"""The calibration script's scenario machinery (not the long solver runs)."""

import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "scripts" / "calibrate_weights.py"


@pytest.fixture(scope="module")
def cal():
    spec = importlib.util.spec_from_file_location("calibrate_weights", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["calibrate_weights"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_named_scenarios_all_build(cal):
    for sc in cal.NAMED:
        p = cal.build(sc)
        assert p is not None, sc.name
        assert len(p.dishes) == len(sc.dishes)


def test_random_scenarios_are_reproducible_and_buildable(cal):
    a = cal.random_scenarios(3, seed=3)
    b = cal.random_scenarios(3, seed=3)
    assert [(s.kitchen, s.chefs, s.dishes) for s in a] == [
        (s.kitchen, s.chefs, s.dishes) for s in b
    ]
    assert all(cal.build(s) is not None for s in a)


def test_build_applies_overrides_and_rubric_is_complete(cal):
    p = cal.build(cal.NAMED[0], chef_planning="after")
    assert p.chef_planning == "after"
    assert {n for n, *_ in cal.RUBRIC} >= {"valid", "balanced", "calm_oven", "few_reheats"}


def test_incompatible_menu_returns_none(cal):
    sc = cal.Scenario("x", "studio", ["jordan"], ["sweet_potatoes"])  # needs a broiler / 500F
    assert cal.build(sc) is None
