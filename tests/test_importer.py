"""Recipe import: ingredient parsing, step drafting, scraping a saved page, shopping lists."""

from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from feast.cli import app
from feast.importer import fetch_recipe, recipe_to_dish, shopping_list
from feast.importer.ingredients import parse_ingredient
from feast.importer.steps import draft_steps
from feast.solver import solve
from feast.spec import load_problem
from feast.spec.schema import Dish
from feast.verify import assert_valid

SAMPLE = Path(__file__).parent / "data" / "sample_recipe.html"
URL = "https://example.com/roast-potatoes"


@pytest.mark.parametrize(
    ("line", "qty", "unit", "item"),
    [
        ("2 cups all-purpose flour, sifted", 2, "cup", "all-purpose flour"),
        ("1½ tsp salt", 1.5, "tsp", "salt"),
        ("1 (14 oz) can diced tomatoes", 1, "can", "diced tomatoes"),
        ("3-4 cloves garlic, minced", 4, "clove", "garlic"),
        ("1 1/2 pounds potatoes", 1.5, "lb", "potatoes"),
        ("2 large eggs", 2, None, "eggs"),
        ("Salt and pepper to taste", None, None, "salt and pepper"),
    ],
)
def test_ingredient_parsing(line, qty, unit, item):
    got = parse_ingredient(line)
    assert (got["quantity"], got["unit"], got["item"]) == (qty, unit, item)


def test_ingredient_parser_never_raises_on_junk():
    for junk in ["", "   ", "???", "1", "½", "(see note)"]:
        assert parse_ingredient(junk)["item"] is not None


def test_steps_find_oven_temperature_time_and_conversions():
    steps = draft_steps(
        ["Preheat oven to 200°C.", "Bake for 25 minutes, then reduce to 350°F and bake 45 minutes."]
    )
    ovens = [d for d in steps if d.oven]
    assert len(ovens) == 2 and not any("reheat" in d.text.lower() for d in steps)
    assert ovens[0].oven == (365, 415)  # 200C = 392F -> 390 +-25
    assert ovens[1].oven == (325, 375)
    assert ovens[1].duration == (41, 49)


def test_scrape_saved_page_and_convert_to_valid_dish():
    raw = fetch_recipe(URL, SAMPLE)
    assert raw.title == "Sample Roast Potatoes" and raw.servings == 6
    dish = recipe_to_dish(raw)
    parsed = Dish.model_validate(dish)
    assert len(parsed.ingredients) == 5 and parsed.source == URL
    roast = [n for n, s in parsed.steps.items() if s.oven and not s.optional]
    assert len(roast) == 2
    assert parsed.steps["reheat"].optional
    for n, s in parsed.steps.items():  # a sequential chain: every step but the first has a parent
        assert n == next(iter(parsed.steps)) or s.after


def test_cli_import_writes_git_ignored_library_and_solves(tmp_path):
    lib = tmp_path / "library"
    (lib / "kitchens").mkdir(parents=True)
    (lib / "chefs").mkdir()
    (lib / "kitchens" / "k.yaml").write_text(
        "oven: {slots: 3, temp_range: [150, 500], ramp: {up: 10, down: 4}}\nburners: []\n"
    )
    (lib / "chefs" / "a.yaml").write_text("name: A\n")
    r = CliRunner().invoke(
        app, ["import", URL, "--html", str(SAMPLE), "--library", str(lib), "--name", "potatoes"]
    )
    assert r.exit_code == 0, r.output
    assert (lib / "imported" / "dishes" / "potatoes.yaml").exists()
    again = CliRunner().invoke(
        app, ["import", URL, "--html", str(SAMPLE), "--library", str(lib), "--name", "potatoes"]
    )
    assert again.exit_code == 1 and "--force" in again.output

    meal = tmp_path / "meal.yaml"
    meal.write_text(
        yaml.safe_dump(
            {
                "serve_at": "19:00",
                "earliest_start": "16:00",
                "kitchen": "k",
                "chefs": ["a"],
                "dishes": ["potatoes"],
                "chef_planning": "after",
            }
        )
    )
    p = load_problem(meal, lib)
    assert_valid(p, solve(p, time_limit=10))

    out = CliRunner().invoke(app, ["shopping", str(meal), "--library", str(lib)])
    assert out.exit_code == 0 and "potatoes" in out.output and "4 clove" in out.output


def test_shopping_list_sums_units_across_dishes(tmp_path):
    lib = tmp_path / "library"
    for kind in ("kitchens", "chefs", "dishes"):
        (lib / kind).mkdir(parents=True)
    (lib / "kitchens" / "k.yaml").write_text("oven: {slots: 1}\n")
    (lib / "chefs" / "a.yaml").write_text("name: A\n")
    for name, ings in {
        "a": [{"quantity": 1, "unit": "cup", "item": "flour"}, {"quantity": 2, "item": "eggs"}],
        "b": [{"quantity": 6, "unit": "tbsp", "item": "flour"}, {"quantity": 1, "item": "egg"}],
    }.items():
        d = {"ingredients": ings, "steps": {"s": {"duration": 5}}}
        (lib / "dishes" / f"{name}.yaml").write_text(yaml.safe_dump(d))
    meal = tmp_path / "m.yaml"
    meal.write_text(
        "serve_at: '19:00'\nearliest_start: '17:00'\nkitchen: k\nchefs: [a]\ndishes: [a, b]\n"
    )
    text = shopping_list(load_problem(meal, lib))
    assert "1½ cup  flour" in text  # 1 cup + 6 tbsp = 1.375 cup -> nearest quarter
    assert "3 " in text and "egg" in text  # 2 eggs + 1 egg
    assert "(a, b)" in text
