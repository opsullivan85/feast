"""The meal-building TUI, driven headlessly with Textual's pilot."""

import asyncio
from pathlib import Path

import yaml
from textual.widgets import DataTable, Input, Static

from feast.spec.compose import library_roots
from feast.tui import MealBuilder

ROOT = Path(__file__).parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "library"


def _isolated_library() -> Path:
    """Only the hand-written reference dishes, plus the real kitchens and chefs: the tracked
    library's own dishes (rice cooker, ...) would change what the list shows."""
    import tempfile

    d = Path(tempfile.mkdtemp(prefix="feast-tui-lib-"))
    (d / "dishes").symlink_to(FIXTURES / "dishes")
    (d / "kitchens").symlink_to(ROOT / "library" / "kitchens")
    (d / "chefs").symlink_to(ROOT / "library" / "chefs")
    return d


ISOLATED = _isolated_library()


def roots():
    return [ISOLATED]


def run(coro):
    return asyncio.run(coro)


def rows(app):
    t = app.query_one("#dishes", DataTable)
    return [str(t.coordinate_to_cell_key((i, 0)).row_key.value) for i in range(t.row_count)]


def test_filter_pick_and_save(tmp_path):
    async def go():
        app = MealBuilder(roots(), out_dir=tmp_path)
        async with app.run_test(size=(140, 40)) as pilot:
            assert set(rows(app)) >= {"ham", "pie", "veggies", "mac_and_cheese", "biscuits"}
            app.query_one("#filter", Input).value = "e -ham -pie"
            await pilot.pause()
            assert set(rows(app)) == {"veggies", "mac_and_cheese", "biscuits"}
            app.query_one("#filter", Input).value = ""
            await pilot.pause()
            app.query_one("#dishes", DataTable).focus()
            await pilot.press("space")  # first row
            await pilot.press("down", "space")
            assert len(app.selected) == 2
            await pilot.press("ctrl+s")
            box = app.query_one("#savebox", Input)
            box.value = "my meal"
            await box.action_submit()
            await pilot.pause()
        return app

    app = run(go())
    saved = yaml.safe_load((tmp_path / "my_meal.yaml").read_text())
    assert saved["dishes"] == app.selected and len(saved["dishes"]) == 2


def test_sort_oven_filter_and_detail(tmp_path):
    async def go():
        app = MealBuilder(roots(), out_dir=tmp_path)
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.press("s")  # name -> active
            assert app.sort == "active"
            t = app.query_one("#dishes", DataTable)
            actives = [t.get_row_at(i)[5] for i in range(t.row_count)]
            assert actives == sorted(actives, key=lambda a: int(a[:-1]))
            await pilot.press("o", "o")  # any -> oven -> no oven
            assert app.oven is False and rows(app) == []
            await pilot.press("o")
            assert app.oven is None and rows(app)
            detail = str(app.query_one("#right", Static).render())
            assert "Ingredients" in detail and "Steps" in detail
        return True

    assert run(go())


def test_check_reports_feasibility(tmp_path):
    async def go():
        app = MealBuilder(roots(), out_dir=tmp_path)
        async with app.run_test(size=(140, 40)) as pilot:
            app.selected = ["pie", "biscuits"]
            await pilot.press("c")
            for _ in range(100):
                await pilot.pause(0.2)
                if "OK" in app.status or "INFEAS" in app.status or "red" in app.status:
                    break
            return app.status

    status = run(go())
    assert "OK" in status, status


def test_starts_from_an_existing_meal(tmp_path):
    meal = tmp_path / "m.yaml"
    meal.write_text("dishes: [ham, pie]\n")
    app = MealBuilder(
        library_roots(meal, ROOT / "library") + [FIXTURES], meal=meal, out_dir=tmp_path
    )
    assert app.selected == ["ham", "pie"]


def cursor(app):
    return app.query_one("#dishes", DataTable).cursor_row


def test_vim_motions(tmp_path):
    async def go():
        app = MealBuilder(roots(), out_dir=tmp_path)
        async with app.run_test(size=(140, 40)) as pilot:
            n = len(rows(app))
            assert cursor(app) == 0
            await pilot.press("j", "j")
            assert cursor(app) == 2
            await pilot.press("k")
            assert cursor(app) == 1
            await pilot.press("G")
            assert cursor(app) == n - 1
            await pilot.press("g", "g")
            assert cursor(app) == 0
            await pilot.press("g", "j")  # a lone g only arms; it must not jump
            assert cursor(app) == 1
            await pilot.press("ctrl+d")
            assert cursor(app) == min(
                n - 1, 1 + (app.query_one("#dishes", DataTable).size.height - 2) // 2
            )
            await pilot.press("ctrl+u")
            assert cursor(app) <= 1
            await pilot.press("G", "x")  # x picks, like space
            assert app.selected == [rows(app)[-1]]
        return True

    assert run(go())


def test_vim_keys_do_not_steal_typing_in_the_filter(tmp_path):
    async def go():
        app = MealBuilder(roots(), out_dir=tmp_path)
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.press("slash")
            await pilot.press("j", "k", "g", "x")
            assert app.query_one("#filter", Input).value == "jkgx"
            assert cursor(app) == 0 and app.selected == []
            await pilot.press("escape")  # back to the list, filter kept
            assert app.focused is app.query_one("#dishes", DataTable)
            assert app.query_one("#filter", Input).value == "jkgx"
        return True

    assert run(go())


def test_colon_commands(tmp_path):
    async def go():
        app = MealBuilder(roots(), out_dir=tmp_path)
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.press("colon")
            assert app.query_one("#cmdbox", Input).has_class("shown")
            await pilot.press(*"sort total", "enter")
            assert app.sort == "total"
            app.run_command(":oven none")
            assert app.oven is False
            app.run_command(":oven any")
            app.query_one("#filter", Input).value = "zzz"
            await pilot.pause()
            app.run_command(":clear")
            await pilot.pause()
            assert app.query_one("#filter", Input).value == "" and rows(app)
            app.run_command(":bogus")
            assert "unknown command" in app.status
            app.selected = ["ham", "pie"]
            app.run_command(":w vimmeal")
            await pilot.pause()
            assert (tmp_path / "vimmeal.yaml").exists()
            app.run_command(":w")  # no name: opens the save box
            assert app.query_one("#savebox", Input).has_class("shown")
            await pilot.press("escape")
            app.run_command(":wq second")
            await pilot.pause()
        return app

    run(go())
    assert (tmp_path / "second.yaml").exists()


def test_colon_q_quits(tmp_path):
    async def go():
        app = MealBuilder(roots(), out_dir=tmp_path)
        async with app.run_test(size=(140, 40)) as pilot:
            app.run_command(":q")
            await pilot.pause()
        return app._exit

    assert run(go())


def ingredient_library(tmp_path):
    lib = tmp_path / "lib"
    (lib / "dishes").mkdir(parents=True)

    def ing(q, unit, item):
        return {"quantity": q, "unit": unit, "item": item}

    for name, ings in {
        "rice": [ing(2, "cup", "rice"), ing(1, "teaspoon", "salt")],
        "chicken": [ing(1, "pound", "chicken"), ing(1, "teaspoon", "salt")],
    }.items():
        d = {"ingredients": ings, "steps": {"cook": {"duration": 10, "burner": "medium"}}}
        (lib / "dishes" / f"{name}.yaml").write_text(yaml.safe_dump(d))
    return [ROOT / "library", lib]


def pane_text(app):
    return str(app.query_one("#right", Static).render())


def test_shopping_list_pane(tmp_path):
    async def go():
        app = MealBuilder(ingredient_library(tmp_path), out_dir=tmp_path, results_dir=tmp_path)
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.press("p")
            assert "Pick some dishes first" in pane_text(app)
            app.selected = ["rice", "chicken"]
            await pilot.press("p")
            text = pane_text(app)
            assert "2 cup" in text and "2 teaspoon" in text and "chicken" in text  # salt summed
            app.run_command(":scale 2")
            await pilot.pause()
            assert "1 quart" in pane_text(app)  # 4 cups, shown in the largest sensible unit
            await pilot.press("d")
            assert app.pane == "detail" and "Ingredients" in pane_text(app)
            app.run_command(":scale nope")
            assert "takes a number" in app.status
        return True

    assert run(go())


def test_solve_from_the_tui_writes_outputs_and_shows_the_checklist(tmp_path):
    async def go():
        app = MealBuilder(roots(), out_dir=tmp_path, results_dir=tmp_path / "results")
        async with app.run_test(size=(140, 40)) as pilot:
            app.selected = ["pie", "biscuits"]
            app.meal_name = "demo"
            app.run_command(":solve 5")
            for _ in range(150):
                await pilot.pause(0.2)
                if app.pane == "schedule" or "red" in app.status:
                    break
            assert app.pane == "schedule", app.status
            assert "ready for" in pane_text(app) and "pie" in pane_text(app)
            # changing the picks makes the shown schedule stale
            app.query_one("#dishes", DataTable).focus()
            await pilot.press("x")
            assert app.pane == "detail"
        return True

    assert run(go())
    out = tmp_path / "results" / "demo"
    assert (out / "schedule.pdf").exists() and (out / "checklist.txt").exists()
    assert "pie" in (out / "shopping.txt").read_text() or (out / "shopping.txt").exists()


def test_solve_requires_picks(tmp_path):
    async def go():
        app = MealBuilder(roots(), out_dir=tmp_path, results_dir=tmp_path)
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.press("r")
            assert "pick some dishes" in app.status
        return True

    assert run(go())


def test_sort_is_visible_in_the_list_bar_and_column_header(tmp_path):
    async def go():
        app = MealBuilder(roots(), out_dir=tmp_path)
        async with app.run_test(size=(140, 40)) as pilot:

            def bar():
                return str(app.query_one("#listbar", Static).render())

            def labels():
                return [str(c.label) for c in app.query_one("#dishes", DataTable).ordered_columns]

            assert "dish name" in bar() and "dish ▲" in labels()
            await pilot.press("s")
            assert (
                "hands-on time" in bar() and "hands-on ▲" in labels() and "dish ▲" not in labels()
            )
            await pilot.press("s")
            assert "total time" in bar() and "total ▲" in labels()
            await pilot.press("s")
            assert "oven temperature" in bar() and "oven ▲" in labels()
            app.query_one("#filter", Input).value = "ham"
            await pilot.pause()
            assert "filter: ham" in bar() and "1 dishes" in bar()
        return True

    assert run(go())


# ---- solve settings: kitchen, cooks, start / finish ---------------------------------------


def test_settings_start_from_the_project_defaults(tmp_path):
    app = MealBuilder(roots(), out_dir=tmp_path, results_dir=tmp_path)
    s = app.settings  # tests/fixtures/feast.yaml
    assert s.kitchen == "home" and s.chefs == ["owen", "selina"]
    assert s.start == "14:00" and s.serve == "19:00"
    meal = tmp_path / "m.yaml"
    meal.write_text("serve_at: asap\nearliest_start: 6pm\nchefs: [owen]\ndishes: [ham]\n")
    s2 = MealBuilder(roots(), meal=meal, out_dir=tmp_path).settings
    assert (s2.start, s2.serve, s2.chefs, s2.kitchen) == ("6pm", "asap", ["owen"], "home")


def test_set_command_validates_and_updates(tmp_path):
    async def go():
        app = MealBuilder(roots(), out_dir=tmp_path, results_dir=tmp_path)
        async with app.run_test(size=(140, 40)) as pilot:
            app.run_command(":set kitchen=studio chefs=jordan start=6pm serve=+3h")
            s = app.settings
            assert (s.kitchen, s.chefs, s.start, s.serve) == ("studio", ["jordan"], "6pm", "+3h")
            app.run_command(":set asap")
            assert app.settings.serve == "asap"
            app.run_command(":set start=teatime")
            assert "can't read the time" in app.status and app.settings.start == "6pm"
            app.run_command(":set kitchen=nowhere")
            assert "can't set" in app.status
            app.run_command(":set chefs=ghost")
            assert "unknown cook" in app.status and app.settings.chefs == ["jordan"]
            await pilot.pause()
            summary = str(app.query_one("#summary", Static).render())
            assert "studio" in summary and "as soon as possible" in summary
        return True

    assert run(go())


def test_r_opens_the_settings_dialog_and_solves_with_the_choices(tmp_path):
    async def go():
        app = MealBuilder(roots(), out_dir=tmp_path, results_dir=tmp_path / "results")
        async with app.run_test(size=(140, 50)) as pilot:
            app.selected = ["pie", "biscuits"]
            app.time_limit = 5
            await pilot.press("r")
            await pilot.pause()
            assert type(app.screen).__name__ == "SettingsScreen"
            screen = app.screen
            screen.query_one("#start").value = "5pm"
            screen.query_one("#serve").value = "+4h"
            screen.query_one("#chefs").deselect_all()
            screen.query_one("#chefs").select("owen")
            await pilot.click("#go")
            for _ in range(200):
                await pilot.pause(0.2)
                if app.pane == "schedule" or "red" in app.status:
                    break
            assert app.pane == "schedule", app.status
            assert (app.settings.start, app.settings.serve, app.settings.chefs) == (
                "5pm", "+4h", ["owen"],
            )  # fmt: skip
            assert "ready for 9:00 PM" in pane_text(app)  # 5pm + 4h
        return True

    assert run(go())
    import json

    plan = json.loads((tmp_path / "results" / "tui" / "schedule.json").read_text())
    chefs = {c for p in plan["placements"] for c in p["block_chefs"]}
    assert chefs == {"Owen"}  # only the cook picked in the dialog


def test_settings_dialog_rejects_bad_input_and_can_be_cancelled(tmp_path):
    async def go():
        app = MealBuilder(roots(), out_dir=tmp_path, results_dir=tmp_path)
        async with app.run_test(size=(140, 50)) as pilot:
            app.selected = ["pie"]
            await pilot.press("r")
            await pilot.pause()
            screen = app.screen
            screen.query_one("#start").value = "whenever"
            await pilot.click("#go")
            await pilot.pause()
            assert type(app.screen).__name__ == "SettingsScreen"  # still open
            assert "can't read the time" in str(screen.query_one("#error").render())
            await pilot.press("escape")
            await pilot.pause()
            assert type(app.screen).__name__ != "SettingsScreen"
            assert app.settings.start == "14:00"  # unchanged
        return True

    assert run(go())
