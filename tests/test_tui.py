"""The meal-building TUI, driven headlessly with Textual's pilot."""

import asyncio
from pathlib import Path

import yaml
from textual.widgets import DataTable, Input, Static

from feast.spec.compose import library_roots
from feast.tui import MealBuilder

ROOT = Path(__file__).parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "library"


def roots():
    return [ROOT / "library", FIXTURES]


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
