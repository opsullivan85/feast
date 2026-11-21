import pytest

from feast.spec import ProblemError, parse_problem


def base(**overrides):
    data = {
        "serve_at": "19:00",
        "earliest_start": "15:00",
        "kitchen": {
            "chefs": [{"name": "A"}],
            "oven": {"slots": 3},
            "burners": [{"name": "m1", "size": "medium"}],
            "pools": {"broiler": 1},
        },
        "dishes": {
            "veg": {
                "steps": {
                    "chop": {"duration": 10, "class": "chopping"},
                    "roast": {
                        "duration": [55, 65],
                        "chef": "start_end",
                        "oven": {"temp": [350, 400]},
                        "after": ["chop"],
                    },
                }
            }
        },
    }
    data.update(overrides)
    return data


def test_parses_scalars_ranges_clocks_and_aliases():
    p = parse_problem(base())
    assert p.serve_at == 19 * 60 and p.earliest_start == 15 * 60
    chop = p.dishes["veg"].steps["chop"]
    assert chop.duration == (10, 10) and chop.step_class == "chopping"
    roast = p.dishes["veg"].steps["roast"]
    assert roast.duration == (55, 65) and roast.oven.temp == (350, 400)
    assert roast.after[0].step == "chop" and roast.heats and not chop.heats


def test_rejects_unknown_predecessor():
    d = base()
    d["dishes"]["veg"]["steps"]["roast"]["after"] = ["nope"]
    with pytest.raises(ProblemError, match="unknown predecessor"):
        parse_problem(d)


def test_rejects_cycle():
    d = base()
    d["dishes"]["veg"]["steps"]["chop"]["after"] = ["roast"]
    with pytest.raises(ProblemError, match="cycle"):
        parse_problem(d)


def test_rejects_oven_temp_outside_oven_range():
    d = base()
    d["dishes"]["veg"]["steps"]["roast"]["oven"]["temp"] = [600, 650]
    with pytest.raises(ProblemError, match="outside oven range"):
        parse_problem(d)


def test_rejects_oven_need_without_oven():
    d = base()
    d["kitchen"].pop("oven")
    with pytest.raises(ProblemError, match="kitchen has none"):
        parse_problem(d)


def test_rejects_burner_too_big_and_unknown_pool():
    d = base()
    d["dishes"]["veg"]["steps"]["chop"]["burner"] = "large"
    d["dishes"]["veg"]["steps"]["chop"]["uses"] = {"mixer": 1}
    with pytest.raises(ProblemError) as e:
        parse_problem(d)
    assert "no burner of size large" in str(e.value) and "unknown resource pool" in str(e.value)


def test_optional_step_cannot_be_a_predecessor():
    d = base()
    steps = d["dishes"]["veg"]["steps"]
    steps["reheat"] = {"duration": 10, "oven": {"temp": 350}, "optional": True, "after": ["roast"]}
    steps["garnish"] = {"duration": 5, "after": ["reheat"]}
    with pytest.raises(ProblemError, match="optional"):
        parse_problem(d)


def test_unknown_field_is_an_error():
    d = base()
    d["dishes"]["veg"]["steps"]["chop"]["typo"] = 1
    with pytest.raises(ProblemError):
        parse_problem(d)


def test_back_to_back_oven_steps_must_be_reachable_by_the_dial():
    d = base()
    d["kitchen"]["oven"] = {"slots": 3, "ramp": {"up": 10, "down": 4}}  # cools 20F per 5-min tick
    steps = d["dishes"]["veg"]["steps"]
    steps["roast"]["oven"] = {"temp": [400, 400]}
    steps["finish"] = {
        "duration": 20,
        "oven": {"temp": [330, 330]},
        "after": [{"step": "roast", "max_lag": 0}],
    }
    with pytest.raises(ProblemError, match="cool 70F"):
        parse_problem(d)
    steps["finish"]["oven"] = {"temp": [385, 385]}  # 15F drop: fine
    parse_problem(d)
    steps["finish"]["after"] = [{"step": "roast"}]  # no max_lag: free to wait for the dial
    steps["finish"]["oven"] = {"temp": [330, 330]}
    parse_problem(d)
