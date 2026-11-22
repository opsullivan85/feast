"""Searching the library, project defaults, and the meal-assembly commands."""

from pathlib import Path

import yaml
from typer.testing import CliRunner

from feast.catalog import describe, list_dishes, search
from feast.cli import app
from feast.importer.library import import_dish
from feast.spec import load_problem
from feast.spec.compose import library_roots

ROOT = Path(__file__).parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "library"
SAMPLE = Path(__file__).parent / "data" / "sample_recipe.html"
runner = CliRunner()


def roots():
    return [ROOT / "library", FIXTURES]


def names(found):
    return [i.name for i in found]


def test_search_words_exclusions_and_filters():
    infos = list_dishes(roots())
    assert set(names(search(infos, ""))) >= {"ham", "pie", "veggies", "mac_and_cheese"}
    assert names(search(infos, "ham")) == ["ham"]
    assert "ham" not in names(search(infos, "-ham"))
    assert "ham" not in names(search(infos, "", oven=False))  # ham needs the oven
    assert all(i.needs_oven for i in search(infos, "", oven=True))
    by_active = search(infos, "", sort="active")
    assert [i.active_min for i in by_active] == sorted(i.active_min for i in by_active)
    assert all(i.active_min <= 30 for i in search(infos, "", max_active=30))


def test_describe_summarises_a_dish():
    only = [FIXTURES]  # the hand-written reference dishes, so the numbers are stable
    info = describe("ham", only)
    assert info.oven_slots == 2 and info.oven_temp == (250, 300)
    assert info.total_min >= 115 and info.active_min > 0
    mac = describe("mac_and_cheese", only)
    assert mac.burners == ["medium", "large"]
    assert describe("nope", only).error


def test_cli_search_and_show():
    r = runner.invoke(app, ["search", "ham"])
    assert r.exit_code == 0 and "ham" in r.output
    r = runner.invoke(app, ["show", "ham"])
    assert r.exit_code == 0 and "heat" in r.output and "oven" in r.output
    assert runner.invoke(app, ["show", "nope"]).exit_code == 1
    assert runner.invoke(app, ["search", "x", "--sort", "bogus"]).exit_code == 2


def test_meal_new_writes_only_what_differs_and_loads_with_defaults(tmp_path):
    r = runner.invoke(app, ["meal", "new", "demo", "ham", "pie", "--out-dir", str(tmp_path)])
    assert r.exit_code == 0, r.output
    data = yaml.safe_load((tmp_path / "demo.yaml").read_text())
    assert data == {"name": "Demo", "dishes": ["ham", "pie"]}
    again = runner.invoke(app, ["meal", "new", "demo", "ham", "--out-dir", str(tmp_path)])
    assert again.exit_code == 2 and "--force" in again.output
    bad = runner.invoke(app, ["meal", "new", "x", "ha", "--out-dir", str(tmp_path)])
    assert bad.exit_code == 2 and "did you mean ham" in bad.output
    custom = runner.invoke(
        app,
        ["meal", "new", "c", "ham", "--out-dir", str(tmp_path), "--serve-at", "18:00",
         "--chefs", "owen,selina,alex"],
    )  # fmt: skip
    assert custom.exit_code == 0
    assert yaml.safe_load((tmp_path / "c.yaml").read_text())["chefs"] == ["owen", "selina", "alex"]


def test_defaults_file_fills_in_kitchen_chefs_and_times(tmp_path):
    (tmp_path / "feast.yaml").write_text(
        "kitchen: home\nchefs: [owen]\nserve_at: '18:00'\nearliest_start: '14:00'\n"
    )
    meal = tmp_path / "m.yaml"
    meal.write_text("dishes: [ham]\n")
    p = load_problem(meal, ROOT / "library")
    assert p.serve_at == 18 * 60 and [c.name for c in p.kitchen.chefs] == ["Owen"]
    meal.write_text("serve_at: '19:30'\nchefs: [owen, selina]\ndishes: [ham]\n")
    p = load_problem(meal, ROOT / "library")  # the meal wins over the defaults
    assert p.serve_at == 19 * 60 + 30 and len(p.kitchen.chefs) == 2


def test_check_command(tmp_path):
    meal = tmp_path / "m.yaml"
    meal.write_text("dishes: [pie, biscuits]\n")
    r = runner.invoke(app, ["check", str(meal)])
    assert r.exit_code == 0 and r.output.startswith("OK"), r.output
    meal.write_text("dishes: [nonexistent]\n")
    r = runner.invoke(app, ["check", str(meal)])
    assert r.exit_code == 2 and "INVALID" in r.output


def test_tune_scaffolds_an_override_that_keeps_the_lineage(tmp_path):
    lib = tmp_path / "library"
    (lib / "kitchens").mkdir(parents=True)
    (lib / "chefs").mkdir()
    (lib / "kitchens" / "k.yaml").write_text("oven: {slots: 2}\n")
    (lib / "chefs" / "a.yaml").write_text("name: A\n")
    import_dish("https://example.com/p", lib, name="roasted_potatoes", html=SAMPLE)
    r = runner.invoke(app, ["tune", "roasted_potatoes", "--library", str(lib)])
    assert r.exit_code == 0, r.output
    text = (lib / "overrides" / "dishes" / "roasted_potatoes.yaml").read_text()
    assert text.count("provenance:") == 1 and "$replace" in text
    assert (
        runner.invoke(app, ["tune", "roasted_potatoes", "--library", str(lib)]).exit_code == 1
    )  # exists
    ok = runner.invoke(app, ["tune", "roasted_potatoes", "--library", str(lib), "--force"])
    assert ok.exit_code == 0 and text.count("provenance:") == 1
    meal = lib / "m.yaml"
    meal.write_text("serve_at: '19:00'\nearliest_start: '16:00'\nkitchen: k\nchefs: [a]\n"
                    "dishes: [roasted_potatoes]\n")  # fmt: skip
    assert load_problem(meal, lib).dishes["roasted_potatoes"].steps
    assert library_roots(meal, lib)


# ---- tags and facets ----------------------------------------------------------------------


def fixture_infos():
    return list_dishes([FIXTURES])


def test_facet_search_tokens():
    infos = fixture_infos()
    assert names(search(infos, "course:side")) == ["mac_and_cheese", "veggies"]
    assert names(search(infos, "role:carb vibe:comforting")) == ["biscuits", "mac_and_cheese"]
    assert names(search(infos, "role:carb -vibe:rich")) == ["biscuits"]
    assert names(search(infos, "diet:vegetarian -course:side -course:bread")) == ["pie"]
    assert names(search(infos, "ingredient:ham")) == ["ham"]  # alias of main:
    assert names(search(infos, "type:roast")) == ["ham", "veggies"]  # alias of kind:
    assert names(search(infos, "pumpkin")) == ["pie"]  # tag values are free-text searchable too
    assert search(infos, "cuisine:martian") == []


def test_cuisine_groups_expand():
    infos = fixture_infos()
    assert names(search(infos, "cuisine:north-american")) == names(infos)  # american + southern
    assert names(search(infos, "cuisine:southern")) == ["biscuits"]
    assert search(infos, "cuisine:asian") == []


def test_derived_facets_come_from_the_steps():
    infos = fixture_infos()
    assert names(search(infos, "uses:oven effort:high")) == ["mac_and_cheese"]  # 46 min hands-on
    assert "ham" in names(search(infos, "uses:oven effort:medium"))
    assert "mac_and_cheese" in names(search(infos, "uses:stove"))
    assert names(search(infos, "time:long")) == ["ham"]
    assert set(names(search(infos, "time:quick"))) <= {"biscuits"}


def test_tag_validation_and_normalisation():
    import pytest
    from pydantic import ValidationError

    from feast.spec.schema import Tags

    t = Tags(
        course="Main",
        role="protein, carb",
        cuisine=["Sri Lankan"],
        vibes=["Light"],
        main="Chicken Thigh",
    )
    assert t.course == "main" and t.role == ["protein", "carb"] and t.cuisine == ["sri-lankan"]
    assert t.main == ["chicken-thigh"]
    for bad in ({"course": "lunch"}, {"role": ["meat"]}, {"vibes": ["zesty"]}, {"diet": ["keto"]}):
        with pytest.raises(ValidationError, match="use one of"):
            Tags(**bad)


def test_tag_command_writes_a_managed_block_and_keeps_the_rest(tmp_path):
    lib = tmp_path / "library"
    (lib / "kitchens").mkdir(parents=True)
    (lib / "chefs").mkdir()
    import_dish("https://example.com/p", lib, name="roasted_potatoes", html=SAMPLE)
    f = lib / "overrides" / "dishes" / "roasted_potatoes.yaml"
    f.write_text(f.read_text() + "# our note\nhot_hold: 10\n")
    run = lambda *a: runner.invoke(app, ["tag", "roasted_potatoes", *a, "--library", str(lib)])  # noqa: E731
    r = run("course=side", "vibes=light,fresh", "cuisine=American")
    assert r.exit_code == 0, r.output
    text = f.read_text()
    assert text.count("\ntags:") == 1 and "# our note\nhot_hold: 10" in text
    assert text.index("end lineage") < text.index("--- tags")  # tags sit after the lineage block
    assert "vibes: [light, fresh]" in text and "cuisine: [american]" in text
    assert run("vibes=crispy", "--add").exit_code == 0
    assert "light, fresh, crispy" in f.read_text()
    assert (
        run("vibes=fresh", "--remove").exit_code == 0
        and "fresh" not in f.read_text().split("vibes:")[1].split("\n")[0]
    )
    assert run("vibes=zesty").exit_code == 2  # not in the vocabulary
    shown = run()
    assert shown.exit_code == 0 and "course: side" in shown.output


def test_tags_command_lists_vocabulary_and_counts():
    r = runner.invoke(app, ["tags"])
    assert r.exit_code == 0 and "course:" in r.output and "vibes:" in r.output
    assert "uses:" in r.output and "effort:" in r.output


def test_search_passes_dash_words_through():
    r = runner.invoke(app, ["search", "-ham", "course:main"])
    assert r.exit_code == 0 and "ham" not in r.output.split()[0:1]


def test_lint_flags_incomplete_dishes_and_passes_good_ones(tmp_path):
    lib = tmp_path / "library"
    (lib / "kitchens").mkdir(parents=True)
    (lib / "chefs").mkdir()
    import_dish("https://example.com/p", lib, name="roasted_potatoes", html=SAMPLE)
    r = runner.invoke(app, ["lint", "roasted_potatoes", "--library", str(lib), "--quick"])
    assert r.exit_code == 1 and "tag 'course' missing" in r.output  # inferred tags are partial
    for a in ("course=side", "role=vegetable", "cuisine=american", "kind=roast", "vibes=savory"):
        assert (
            runner.invoke(app, ["tag", "roasted_potatoes", a, "--library", str(lib)]).exit_code == 0
        )
    r = runner.invoke(app, ["lint", "roasted_potatoes", "--library", str(lib), "--quick"])
    assert "course" not in r.output and "tag 'main'" not in r.output
    assert runner.invoke(app, ["lint", "nonexistent_dish", "--library", str(lib)]).exit_code == 1


def test_import_rejects_generic_and_duplicate_names(tmp_path):
    lib = tmp_path / "library"
    one = runner.invoke(
        app,
        [
            "import",
            "https://example.com/p",
            "--html",
            str(SAMPLE),
            "--library",
            str(lib),
            "--name",
            "ham",
        ],
    )
    assert one.exit_code == 1 and "at least two words" in one.output
    args = ["import", "https://example.com/p", "--html", str(SAMPLE), "--library", str(lib)]
    assert runner.invoke(app, [*args, "--name", "roasted_potatoes"]).exit_code == 0
    again = runner.invoke(app, [*args, "--name", "roasted_potatoes"])
    assert again.exit_code == 1 and "choose a more specific name" in again.output


def test_tag_with_an_empty_value_clears_the_facet(tmp_path):
    lib = tmp_path / "library"
    (lib / "kitchens").mkdir(parents=True)
    (lib / "chefs").mkdir()
    import_dish("https://example.com/p", lib, name="roasted_potatoes", html=SAMPLE)
    base = ["tag", "roasted_potatoes", "--library", str(lib)]
    assert runner.invoke(app, [*base, "diet=vegan,gluten-free", "vibes=savory"]).exit_code == 0
    r = runner.invoke(app, [*base, "diet="])
    assert r.exit_code == 0 and "diet" not in r.output
    assert "vibes: [savory]" in runner.invoke(app, base).output
    assert runner.invoke(app, [*base, "diet"]).exit_code == 2  # no '=': a mistake, not a clear


def test_imported_desserts_and_salads_get_no_hot_hold():
    from feast.importer.convert import RawRecipe, recipe_to_dish

    def dish(title, category):
        raw = RawRecipe(
            title=title,
            ingredients=["2 cups flour", "1 cup sugar"],
            instructions=["Mix the batter.", "Bake at 350°F for 30 minutes."],
            category=category,
        )
        return recipe_to_dish(raw)

    assert "hot_hold" not in dish("Vanilla Cake", "Dessert")
    assert dish("Dinner Rolls", "Side Dish")["hot_hold"] == 30


def test_main_facet_matches_a_word_of_a_hyphenated_ingredient():
    from feast.catalog import DishInfo, search
    from feast.spec.schema import Tags

    def dish(name, main):
        return DishInfo(name=name, tags=Tags(main=main, course="staple"))

    infos = [
        dish("white_rice_plain", ["rice"]),
        dish("brown_rice_nutty", ["brown-rice"]),
        dish("rice_vermicelli_soaked", ["rice-vermicelli"]),
        dish("baked_potatoes_plain", ["potato"]),
    ]
    assert [i.name for i in search(infos, "main:rice")] == [
        "brown_rice_nutty", "rice_vermicelli_soaked", "white_rice_plain",
    ]  # fmt: skip
    assert [i.name for i in search(infos, "main:brown-rice")] == ["brown_rice_nutty"]
    assert [i.name for i in search(infos, "course:staple -main:rice")] == ["baked_potatoes_plain"]
    assert search(infos, "main:ric") == []  # whole words only
