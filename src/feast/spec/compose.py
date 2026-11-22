"""Compose a small *meal* file out of a reusable library.

A meal names a kitchen, some chefs and some dishes; the definitions live in library files::

    library/kitchens/home.yaml      # oven, burners, pools        (name = file stem)
    library/chefs/selina.yaml       # name: Selina, preferences: {...}
    library/dishes/ham.yaml         # steps: {...}, hot_hold: ...

    # meals/friendsgiving.yaml
    serve_at: "19:00"
    earliest_start: "14:00"
    kitchen: home
    chefs: [owen, selina]
    dishes: [ham, pie, veggies]

Everything may also be written inline, and any referenced item can be tweaked in place::

    kitchen: {from: home, oven: {slots: 2}}                 # library kitchen + overrides
    chefs:   [owen, {from: selina, preferences: {baking: 3}}, {name: Guest}]
    dishes:  [ham, {pie: {hot_hold: 0}}, {salad: {steps: {...}}}]   # override / inline

``from`` merges the library item with the given overrides (dicts merge recursively, anything
else is replaced). A dish entry with no ``steps`` and no ``from`` is an override of the library
dish of the same name. The result is the plain, fully inline dict that
:func:`feast.spec.load.parse_problem` validates.
"""

from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import yaml

from feast.spec.errors import ProblemError

KINDS = {"kitchen": "kitchens", "chef": "chefs", "dish": "dishes"}


def library_roots(meal_path: Path, explicit: str | Path | None = None) -> list[Path]:
    """Directories searched (in order) for ``kitchens/``, ``chefs/`` and ``dishes/``."""
    roots: list[Path] = []
    if explicit:
        roots.append(Path(explicit))
    roots += [Path(p) for p in os.environ.get("FEAST_LIBRARY", "").split(os.pathsep) if p]
    here = meal_path.resolve().parent
    roots += [here / "library", here.parent / "library", Path.cwd() / "library"]
    seen: list[Path] = []
    for r in roots:
        # <root>/imported holds recipes pulled in by `feast import`; it is git-ignored, and
        # tracked library items win over imported ones of the same name.
        for cand in (r, r / "imported"):
            if cand not in seen:
                seen.append(cand)
    return seen


DEFAULT_KEYS = ("kitchen", "chefs", "serve_at", "earliest_start")


def find_defaults(meal_path: Path) -> Path | None:
    """``feast.yaml`` next to the meal file or in a parent directory, else ``$FEAST_DEFAULTS``,
    else the working directory."""
    here = meal_path.resolve().parent
    for d in [here, *here.parents[:3]]:
        f = d / "feast.yaml"
        if f.is_file():
            return f
    env = os.environ.get("FEAST_DEFAULTS")
    if env and Path(env).is_file():
        return Path(env)
    f = Path.cwd() / "feast.yaml"
    return f if f.is_file() else None


def with_defaults(data: Any, meal_path: Path) -> Any:
    """Fill in kitchen / chefs / serve_at / earliest_start the meal file leaves out from the
    project's ``feast.yaml``: the usual kitchen, cooks and times, so a meal can be just dishes."""
    f = find_defaults(meal_path)
    if f is None or not isinstance(data, dict):
        return data
    defaults = yaml.safe_load(f.read_text()) or {}
    extra = {k: v for k, v in defaults.items() if k in DEFAULT_KEYS and k not in data}
    if isinstance(data.get("kitchen"), dict) and "chefs" in data.get("kitchen", {}):
        extra.pop("chefs", None)  # chefs given inside an inline kitchen
    return {**extra, **data}


def available(roots: list[Path], kind: str) -> list[str]:
    names: set[str] = set()
    for r in roots:
        d = r / KINDS[kind]
        if d.is_dir():
            names |= {p.stem for p in d.glob("*.yaml")}
    return sorted(names)


def find(kind: str, name: str, roots: list[Path]) -> Path | None:
    for r in roots:
        f = r / KINDS[kind] / f"{name}.yaml"
        if f.is_file():
            return f
    return None


def find_override(name: str, roots: list[Path]) -> Path | None:
    """Tracked tuning of a dish: ``<root>/overrides/dishes/<name>.yaml``.
    It is merged over the dish; ``key: null`` removes a key (e.g. a step)."""
    for r in roots:
        f = r / "overrides" / "dishes" / f"{name}.yaml"
        if f.is_file():
            return f
    return None


def _load(f: Path) -> dict[str, Any]:
    with open(f) as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict):
        raise ProblemError(f"{f}: expected a mapping")
    return data


def _lookup(kind: str, name: str, roots: list[Path]) -> dict[str, Any]:
    f = find(kind, name, roots)
    if f is None:
        have = ", ".join(available(roots, kind)) or "(none found)"
        searched = ", ".join(str(r) for r in roots)
        raise ProblemError(f"unknown {kind} '{name}'. Available: {have}\n  searched: {searched}")
    data = _load(f)
    if kind == "dish":
        over = find_override(name, roots)
        if over is not None:
            data = deep_merge(data, _load(over))
    return data


def deep_merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if v is None:
            out.pop(k, None)  # null removes a key
        elif isinstance(v, dict) and v.get("$replace"):
            # "$replace: true" discards the base value and uses the rest of this mapping
            out[k] = deep_merge({}, {kk: vv for kk, vv in v.items() if kk != "$replace"})
        elif isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _resolve(kind: str, name: str | None, body: Any, roots: list[Path]) -> dict[str, Any]:
    """One library reference / override / inline definition -> a plain dict."""
    if body is None:
        body = {}
    if not isinstance(body, dict):
        raise ProblemError(f"{kind} '{name}': expected a mapping, got {type(body).__name__}")
    base_name = body.get("from")
    if base_name is not None:
        rest = {k: v for k, v in body.items() if k != "from"}
        return deep_merge(_lookup(kind, base_name, roots), rest)
    if kind == "dish" and name is not None and "steps" not in body:
        return deep_merge(_lookup(kind, name, roots), body)  # override of the library dish
    return body


def compose(data: Any, roots: list[Path]) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ProblemError("problem file must be a mapping")
    out = {k: v for k, v in data.items() if k not in ("kitchen", "chefs", "dishes")}

    # --- kitchen -------------------------------------------------------------------------
    k = data.get("kitchen")
    if isinstance(k, str):
        kitchen = _lookup("kitchen", k, roots)
    elif isinstance(k, dict):
        kitchen = _resolve("kitchen", None, k, roots)
    else:
        raise ProblemError("'kitchen' must be a library name or a mapping")
    kitchen = copy.deepcopy(kitchen)

    # --- chefs ---------------------------------------------------------------------------
    chefs_in = data.get("chefs")
    if chefs_in is not None:
        if "chefs" in kitchen:
            raise ProblemError("chefs given both at the top level and inside the kitchen")
        if not isinstance(chefs_in, list):
            raise ProblemError("'chefs' must be a list of library names / mappings")
        chefs = []
        for c in chefs_in:
            chefs.append(
                _lookup("chef", c, roots)
                if isinstance(c, str)
                else _resolve("chef", None, c, roots)
            )
        names = [c.get("name") for c in chefs]
        if len(set(names)) != len(names):
            raise ProblemError(f"duplicate chefs: {names}")
        kitchen["chefs"] = chefs
    out["kitchen"] = kitchen

    # --- dishes --------------------------------------------------------------------------
    d = data.get("dishes")
    dishes: dict[str, Any] = {}

    def add(name: str, body: Any) -> None:
        if name in dishes:
            raise ProblemError(f"dish '{name}' listed twice")
        dishes[name] = _resolve("dish", name, body, roots)

    if isinstance(d, list):
        for item in d:
            if isinstance(item, str):
                add(item, None)
            elif isinstance(item, dict) and len(item) == 1:
                ((n, b),) = item.items()
                add(n, b)
            else:
                raise ProblemError(f"dish entry {item!r}: use a name or a single-key mapping")
    elif isinstance(d, dict):
        for n, b in d.items():
            add(n, b)
    else:
        raise ProblemError("'dishes' must be a list or a mapping")
    out["dishes"] = dishes
    return out
