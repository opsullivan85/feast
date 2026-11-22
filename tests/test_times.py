"""Friendly times, 'as soon as possible' finish times, and the command-line overrides."""

from datetime import datetime

import pytest
import yaml
from typer.testing import CliRunner

from feast.cli import app
from feast.solver import Infeasible, solve
from feast.solver.solve import _solve_fixed
from feast.spec import ProblemError, load_problem, parse_problem
from feast.times import parse_clock, parse_relative, resolve_times
from tests.helpers import problem

runner = CliRunner()


@pytest.mark.parametrize(
    ("text", "minutes"),
    [("18:00", 1080), ("6pm", 1080), ("6:30 PM", 1110), ("12am", 0), ("12pm", 720),
     ("7", 420), ("25:30", 1530), ("9a", 540)],
)  # fmt: skip
def test_parse_clock(text, minutes):
    assert parse_clock(text) == minutes


def test_parse_clock_now_rounds_up_to_the_tick():
    assert parse_clock("now", now=datetime(2026, 11, 22, 17, 52, 10)) == 17 * 60 + 55
    assert parse_clock("now", now=datetime(2026, 11, 22, 18, 0, 0)) == 18 * 60
    assert parse_clock("now", tick=15, now=datetime(2026, 11, 22, 18, 1)) == 18 * 60 + 15


@pytest.mark.parametrize("bad", ["teatime", "13pm", "0pm", "7:75", ""])
def test_parse_clock_rejects_nonsense(bad):
    with pytest.raises(ProblemError, match="can't read"):
        parse_clock(bad)


def test_parse_relative():
    assert parse_relative("+4h") == 240 and parse_relative("+90m") == 90
    assert parse_relative("+2h30m") == 150 and parse_relative("+1.5h") == 90
    assert parse_relative("19:00") is None
    with pytest.raises(ProblemError):
        parse_relative("+soon")


def test_resolve_times():
    d = resolve_times({"earliest_start": "6pm", "serve_at": "+3h"})
    assert d["earliest_start"] == 1080 and d["serve_at"] == 1260 and "asap" not in d
    d = resolve_times({"earliest_start": "6pm", "serve_at": "ASAP"})
    assert d["asap"] is True and d["serve_at"] > 1080 + 600
    assert resolve_times({"earliest_start": "6pm", "serve_at": "9pm"})["serve_at"] == 1260
    with pytest.raises(ProblemError, match="needs an earliest_start"):
        resolve_times({"serve_at": "asap"})


def asap_problem(steps, **kw):
    p = problem({"d": steps}, **{"start": "17:00", "serve": "23:00", **kw})
    return p.model_copy(update={"asap": True})


def test_asap_finds_the_earliest_feasible_finish():
    steps = {
        "prep": {"duration": 20, "chef": "active"},
        "cook": {"duration": 40, "chef": "none", "after": ["prep"]},
    }
    p = asap_problem(steps)
    s = solve(p, time_limit=10)
    assert s.serve_at == p.earliest_start + 60  # 20 + 40, nothing can go faster
    assert any("earliest possible" in n for n in s.notes)


def test_asap_accounts_for_the_slow_oven():
    steps = {"roast": {"duration": 30, "chef": "none", "oven": {"temp": [400, 400], "settle": 0}}}
    oven = {"slots": 1, "temp_range": [150, 500], "ambient": 70, "ramp": {"up": 10, "down": 4}}
    p = asap_problem(steps, oven=oven)
    s = solve(p, time_limit=10)
    fixed = p.model_copy(update={"asap": False, "chef_planning": "after"})
    earlier = fixed.model_copy(update={"serve_at": s.serve_at - 5})
    with pytest.raises(Infeasible):  # one tick earlier cannot work...
        _solve_fixed(earlier, time_limit=10, workers=4, seed=0, assign=False)
    assert s.serve_at - p.earliest_start >= 60  # ...because the dial needs ~30 min to reach 400


def test_asap_reports_when_nothing_finishes_in_time():
    p = asap_problem({"x": {"duration": 20 * 60, "chef": "none"}})  # 20 hours > the 14h horizon
    with pytest.raises(Infeasible, match="no schedule finishes within"):
        solve(p, time_limit=5)


def test_a_meal_file_can_say_asap(tmp_path):
    meal = tmp_path / "m.yaml"
    meal.write_text(
        yaml.safe_dump(
            {
                "serve_at": "asap",
                "earliest_start": "6pm",
                "kitchen": {"chefs": [{"name": "A"}]},
                "dishes": {"d": {"steps": {"s": {"duration": 10}}}},
            }
        )  # fmt: skip
    )
    p = load_problem(meal)
    assert p.asap and p.earliest_start == 1080
    assert solve(p, time_limit=5).serve_at == 1080 + 10


def test_overrides_replace_the_files_values(tmp_path):
    meal = tmp_path / "m.yaml"
    meal.write_text("dishes: [pie]\n")
    p = load_problem(
        meal, overrides={"earliest_start": "3pm", "serve_at": "+5h", "chefs": ["owen"]}
    )
    assert (p.earliest_start, p.serve_at) == (15 * 60, 20 * 60)
    assert [c.name for c in p.kitchen.chefs] == ["Owen"]
    p = load_problem(meal, overrides={"kitchen": "studio", "serve_at": None})  # None = no change
    assert p.kitchen.oven.slots == 1 and p.serve_at == 19 * 60


def test_cli_overrides_and_conflicts(tmp_path):
    meal = tmp_path / "m.yaml"
    meal.write_text("dishes: [pie, biscuits]\n")
    ok = runner.invoke(app, ["check", str(meal), "--start", "3pm", "--serve", "+5h"])
    assert ok.exit_code == 0 and "ready by 8:00 PM" in ok.output, ok.output
    asap = runner.invoke(app, ["check", str(meal), "--start", "6pm", "--asap"])
    assert asap.exit_code == 0 and "earliest possible" in asap.output, asap.output
    both = runner.invoke(app, ["check", str(meal), "--asap", "--serve", "7pm"])
    assert both.exit_code == 2 and "conflict" in both.output
    bad = runner.invoke(app, ["check", str(meal), "--start", "teatime"])
    assert bad.exit_code == 2 and "can't read the time" in bad.output


def test_meal_new_accepts_friendly_times(tmp_path):
    r = runner.invoke(
        app,
        ["meal", "new", "weekday", "pie", "--serve-at", "asap", "--start", "6pm",
         "--out-dir", str(tmp_path)],
    )  # fmt: skip
    assert r.exit_code == 0, r.output
    data = yaml.safe_load((tmp_path / "weekday.yaml").read_text())
    assert data["serve_at"] == "asap" and data["earliest_start"] == "6pm"
    assert load_problem(tmp_path / "weekday.yaml").asap


def test_parse_problem_still_rejects_unaligned_times():
    with pytest.raises(ProblemError, match="multiple of tick"):
        parse_problem(
            {
                "serve_at": 1143,
                "earliest_start": 1080,
                "kitchen": {"chefs": [{"name": "A"}]},
                "dishes": {"d": {"steps": {"s": {"duration": 5}}}},
            }  # fmt: skip
        )
