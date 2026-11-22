"""Lineage: provenance in imported dishes, the tracked source manifest, sync, overrides."""

from pathlib import Path

import pytest
import yaml

from feast.importer import library as lib
from feast.importer.library import import_dish, is_edited, lineage, read_sources, sync
from feast.spec import ProblemError, load_problem
from feast.spec.compose import deep_merge, library_roots
from feast.spec.schema import Dish

SAMPLE = Path(__file__).parent / "data" / "sample_recipe.html"
URL = "https://example.com/roast-potatoes"


@pytest.fixture
def library(tmp_path):
    root = tmp_path / "library"
    (root / "kitchens").mkdir(parents=True)
    (root / "chefs").mkdir()
    (root / "kitchens" / "k.yaml").write_text("oven: {slots: 2, temp_range: [150, 500]}\n")
    (root / "chefs" / "a.yaml").write_text("name: A\n")
    return root


@pytest.fixture
def offline(monkeypatch):
    """Serve the saved sample page for every URL."""
    real = lib.fetch_recipe
    monkeypatch.setattr(lib, "fetch_recipe", lambda url, html=None: real(url, SAMPLE))


def test_import_records_provenance_and_source(library):
    path, raw, dish = import_dish(URL, library, name="roasted_potatoes", html=SAMPLE)
    prov = Dish.model_validate(yaml.safe_load(path.read_text())).provenance
    assert prov is not None and prov.url == URL and prov.original_title == raw.title
    assert prov.retrieved_at.endswith("+00:00") and len(prov.source_sha256) == 64
    assert "recipe-scrapers" in prov.importer
    # the lineage is recorded in the tracked dish file, not only in the git-ignored draft
    tracked = yaml.safe_load(lib.override_path(library, "roasted_potatoes").read_text())
    assert tracked["provenance"] == dish["provenance"]
    assert read_sources(library)["roasted_potatoes"]["url"] == URL


def test_editing_an_imported_file_is_detected(library):
    path, *_ = import_dish(URL, library, name="roasted_potatoes", html=SAMPLE)
    assert not is_edited(path)
    data = yaml.safe_load(path.read_text())
    data["steps"]["roast"]["duration"] = [1, 2]
    path.write_text(yaml.safe_dump(data))
    assert is_edited(path)
    roots = library_roots(library / "x.yaml", library)
    assert lineage("roasted_potatoes", roots).edited


def test_lineage_lists_url_and_override_keys(library):
    import_dish(URL, library, name="roasted_potatoes", html=SAMPLE)
    f = library / "overrides" / "dishes" / "roasted_potatoes.yaml"
    f.write_text(f.read_text() + "hot_hold: 10\nsteps:\n  roast: {duration: [30, 40]}\n")
    ln = lineage("roasted_potatoes", library_roots(library / "x.yaml", library))
    assert ln.url == URL and not ln.tracked and not ln.edited
    assert ln.override_keys == ["hot_hold", "steps.roast"]


def test_overrides_merge_remove_and_replace(library):
    import_dish(URL, library, name="roasted_potatoes", html=SAMPLE)
    over = library / "overrides" / "dishes"
    f = over / "roasted_potatoes.yaml"
    head = f.read_text()  # the lineage block written by the import
    f.write_text(head + "hot_hold: 10\nsteps:\n  roast: {duration: [30, 40]}\n  reheat: null\n")
    meal = library / "m.yaml"
    meal.write_text(
        "serve_at: '19:00'\nearliest_start: '16:00'\nkitchen: k\nchefs: [a]\n"
        "dishes: [roasted_potatoes]\n"
    )
    d = load_problem(meal, library).dishes["roasted_potatoes"]
    assert d.hot_hold == 10 and d.steps["roast"].duration == (30, 40)
    assert "reheat" not in d.steps and "toss" in d.steps

    f.write_text(head + "hot_hold: null\nsteps:\n  $replace: true\n  only: {duration: [5, 6]}\n")
    d = load_problem(meal, library).dishes["roasted_potatoes"]
    assert list(d.steps) == ["only"] and d.ingredients  # ingredients still from the import


def test_deep_merge_null_and_replace_semantics():
    base = {"a": {"x": 1, "y": 2}, "b": 1}
    assert deep_merge(base, {"a": {"x": None}}) == {"a": {"y": 2}, "b": 1}
    assert deep_merge(base, {"a": {"$replace": True, "z": 3}}) == {"a": {"z": 3}, "b": 1}


def test_sync_rebuilds_missing_and_protects_hand_edits(library, offline):
    import_dish(URL, library, name="roasted_potatoes", html=SAMPLE)
    lib.imported_path(library, "roasted_potatoes").unlink()  # a fresh clone: lineage only
    assert sync(library) == [("roasted_potatoes", "imported")]
    assert sync(library) == [("roasted_potatoes", "present")]
    assert sync(library, refresh=True) == [("roasted_potatoes", "unchanged")]

    target = lib.imported_path(library, "roasted_potatoes")
    data = yaml.safe_load(target.read_text())
    data["hot_hold"] = 5
    target.write_text(yaml.safe_dump(data))
    [(_, what)] = sync(library, refresh=True)
    assert what.startswith("skipped")
    assert yaml.safe_load(target.read_text())["hot_hold"] == 5  # untouched
    assert sync(library, refresh=True, force=True) == [("roasted_potatoes", "unchanged")]


def test_sync_reports_a_failed_source(library, monkeypatch):
    def boom(url, html=None):
        raise ProblemError("offline")

    monkeypatch.setattr(lib, "fetch_recipe", boom)
    lib.write_lineage(library, "x", {"url": URL})
    [(name, what)] = sync(library)
    assert name == "x" and what.startswith("FAILED")


def test_lineage_block_is_rewritten_in_place_keeping_our_tuning(library):
    import_dish(URL, library, name="roasted_potatoes", html=SAMPLE)
    f = lib.override_path(library, "roasted_potatoes")
    f.write_text(f.read_text() + "# our note\nhot_hold: 10\n")
    lib.write_lineage(library, "roasted_potatoes", {"url": "https://example.com/other"})
    text = f.read_text()
    assert text.count("provenance:") == 1 and "https://example.com/other" in text
    assert "# our note\nhot_hold: 10" in text


def test_stale_when_the_draft_changed_since_tuning(library):
    import_dish(URL, library, name="roasted_potatoes", html=SAMPLE)
    roots = library_roots(library / "x.yaml", library)
    assert not lineage("roasted_potatoes", roots).stale
    lib.write_lineage(
        library,
        "roasted_potatoes",
        {"url": URL, "retrieved_at": "t", "importer": "x", "generated_sha256": "0" * 64},
    )
    assert lineage("roasted_potatoes", roots).stale
