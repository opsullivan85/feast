"""CLI commands for finding dishes and assembling meals: search, show, check, meal new, tune."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
import yaml

from feast.schedule import fmt_clock
from feast.solver import Infeasible, solve
from feast.spec import ProblemError, load_problem

LIBRARY_OPT = typer.Option(help="library directory")

# Options that override the meal file's kitchen / cooks / times (shared by solve and check)
START_OPT = typer.Option(help="start no earlier than: 18:00, 6pm, now")
SERVE_OPT = typer.Option(help="finish at: 19:00, 7pm, +4h (after the start) or asap")
ASAP_OPT = typer.Option("--asap", help="finish as early as possible (same as --serve asap)")
KITCHEN_OPT = typer.Option(help="kitchen from the library, e.g. big")
CHEFS_OPT = typer.Option(help="comma-separated cooks from the library, e.g. owen,selina,alex")


def time_overrides(
    start: str | None,
    serve: str | None,
    asap: bool,
    kitchen: str | None,
    chefs: str | None,
) -> dict[str, object]:
    """Command-line overrides for load_problem (None values are ignored there)."""
    if asap and serve and serve.lower() != "asap":
        raise ProblemError("--asap and --serve conflict: use one")
    return {
        "earliest_start": start,
        "serve_at": "asap" if asap else serve,
        "kitchen": kitchen,
        "chefs": [c.strip() for c in chefs.split(",") if c.strip()] if chefs else None,
    }


def _roots(library: Path | None) -> list[Path]:
    from feast.spec.compose import library_roots

    return library_roots(Path("meals") / "x.yaml", library)


def register(app: typer.Typer) -> None:
    @app.command("search", context_settings={"ignore_unknown_options": True})
    def search_cmd(
        query: Annotated[list[str] | None, typer.Argument(help="words; -word excludes")] = None,
        oven: Annotated[
            bool | None, typer.Option("--oven/--no-oven", help="needs the oven")
        ] = None,
        max_active: Annotated[int | None, typer.Option(help="most hands-on minutes")] = None,
        max_total: Annotated[int | None, typer.Option(help="most minutes start to finish")] = None,
        sort: Annotated[str, typer.Option(help="name | active | total | temp")] = "name",
        library: Annotated[Path | None, LIBRARY_OPT] = None,
    ) -> None:
        """Find dishes by words and facets: `feast search chicken -rice cuisine:asian vibe:light`.

        Facets: course role cuisine kind main diet vibe uses effort time (see `feast tags`)."""
        from feast.catalog import SORTS, list_dishes, search

        if sort not in SORTS:
            typer.secho(f"--sort must be one of {', '.join(SORTS)}", fg="red", err=True)
            raise typer.Exit(2)
        found = search(
            list_dishes(_roots(library)),
            " ".join(query or []),
            oven=oven,
            max_active=max_active,
            max_total=max_total,
            sort=sort,
        )
        width = min(46, max((len(i.name) for i in found), default=10))
        for i in found:
            temp = f"{i.oven_temp[0]}-{i.oven_temp[1]}F" if i.oven_temp else "no oven"
            burners = "+".join(i.burners) or "-"
            err = f"  !! {i.error}" if i.error else ""
            typer.echo(
                f"{i.name:<{width}} {i.title[:34]:<34} {i.active_min:>3}m active "
                f"{i.total_min:>4}m total  {temp:<11} burners:{burners}{err}"
            )
        if not found:
            typer.echo("(no dishes match)")

    @app.command("show")
    def show_cmd(
        dish: Annotated[str, typer.Argument(help="dish name")],
        library: Annotated[Path | None, LIBRARY_OPT] = None,
    ) -> None:
        """Show a dish as it will be used: source, ingredients and steps (after tuning)."""
        from feast.catalog import describe

        info = describe(dish, _roots(library))
        if info.error or info.dish is None:
            typer.secho(info.error or f"unknown dish '{dish}'", fg="red", err=True)
            raise typer.Exit(1)
        typer.echo(f"{info.name}: {info.title}")
        if info.url:
            typer.echo(f"  source: {info.url}")
        typer.echo(f"  {info.active_min} min hands-on, {info.total_min} min start to finish")
        typer.echo("  ingredients: " + (", ".join(info.ingredients) or "(none recorded)"))
        for name, st in info.dish.steps.items():
            res = []
            if st.oven:
                res.append(f"oven {st.oven.temp[0]}-{st.oven.temp[1]}F x{st.oven.slots}")
            if st.burner:
                res.append(f"burner {st.burner.value}")
            after = ", ".join(e.step for e in st.after)
            opt = " (optional)" if st.optional else ""
            typer.echo(
                f"  - {name}{opt}: {st.duration[0]}-{st.duration[1]}m {st.step_class} "
                f"chef={st.chef.value} {' '.join(res)}" + (f" after [{after}]" if after else "")
            )

    @app.command("check")
    def check_cmd(
        problem_file: Annotated[Path, typer.Argument(help="meal YAML")],
        library: Annotated[Path | None, LIBRARY_OPT] = None,
        time_limit: Annotated[float, typer.Option(help="solver time limit (s)")] = 10.0,
        start: Annotated[str | None, START_OPT] = None,
        serve: Annotated[str | None, SERVE_OPT] = None,
        asap: Annotated[bool, ASAP_OPT] = False,
        kitchen: Annotated[str | None, KITCHEN_OPT] = None,
        chefs: Annotated[str | None, CHEFS_OPT] = None,
    ) -> None:
        """Validate a meal file and check that a schedule exists (fast; writes nothing)."""
        try:
            problem = load_problem(
                problem_file, library, time_overrides(start, serve, asap, kitchen, chefs)
            )
        except ProblemError as e:
            typer.secho(f"INVALID: {e}", fg="red", err=True)
            raise typer.Exit(2) from e
        problem = problem.model_copy(update={"chef_planning": "after"})
        try:
            schedule = solve(problem, time_limit=time_limit, assign=False)
        except Infeasible as e:
            typer.secho(f"INFEASIBLE: {e}", fg="red", err=True)
            raise typer.Exit(1) from e
        typer.echo(
            f"OK: {len(problem.dishes)} dishes ({', '.join(problem.dishes)}) "
            f"can be ready by {fmt_clock(schedule.serve_at)}"
            + (" (earliest possible)" if problem.asap else "")
        )

    @app.command("tui")
    def tui_cmd(
        meal: Annotated[Path | None, typer.Argument(help="start from this meal file")] = None,
        library: Annotated[Path | None, LIBRARY_OPT] = None,
    ) -> None:
        """Browse the dish library, pick dishes, check feasibility and save a meal file."""
        from feast.tui import run

        run(_roots(library), meal)

    meal_app = typer.Typer(help="Create meal files.")
    app.add_typer(meal_app, name="meal")

    @meal_app.command("new")
    def meal_new_cmd(
        name: Annotated[str, typer.Argument(help="meal name; writes meals/<name>.yaml")],
        dishes: Annotated[list[str], typer.Argument(help="dish names from the library")],
        kitchen: Annotated[str | None, typer.Option(help="default: feast.yaml")] = None,
        chefs: Annotated[
            str | None, typer.Option(help="comma-separated; default: feast.yaml")
        ] = None,
        serve_at: Annotated[
            str | None, typer.Option(help="e.g. 19:00; default: feast.yaml")
        ] = None,
        start: Annotated[
            str | None, typer.Option(help="earliest start; default: feast.yaml")
        ] = None,
        out_dir: Annotated[Path, typer.Option(help="where meal files live")] = Path("meals"),
        library: Annotated[Path | None, LIBRARY_OPT] = None,
        force: Annotated[bool, typer.Option(help="overwrite an existing file")] = False,
    ) -> None:
        """Write a small meal file: just dishes, plus whatever differs from feast.yaml."""
        from feast.meals import write_meal

        try:
            target = write_meal(
                name,
                dishes,
                _roots(library),
                out_dir=out_dir,
                force=force,
                kitchen=kitchen,
                chefs=chefs,
                serve_at=serve_at,
                start=start,
            )
        except ProblemError as e:
            typer.secho(str(e), fg="red", err=True)
            raise typer.Exit(2) from e
        typer.echo(f"wrote {target}; next: feast check {target}")

    @app.command("lint")
    def lint_cmd(
        dishes: Annotated[
            list[str] | None, typer.Argument(help="dish names (default: all)")
        ] = None,
        library: Annotated[Path | None, LIBRARY_OPT] = None,
        quick: Annotated[bool, typer.Option(help="skip the scheduling check")] = False,
    ) -> None:
        """Check dishes are complete (tags, ingredients, sane steps, provenance) and can be
        scheduled alone. Exit status 1 if any dish has problems."""
        from feast.lint import lint_dish
        from feast.spec.compose import available

        roots = _roots(library)
        failed = 0
        for name in dishes or available(roots, "dish"):
            problems = lint_dish(name, roots, solve_alone=not quick)
            if problems:
                failed += 1
                typer.secho(f"{name}: {len(problems)} problem(s)", fg="red")
                for p in problems:
                    typer.echo(f"  - {p}")
            else:
                typer.echo(f"{name}: ok")
        if failed:
            raise typer.Exit(1)

    @app.command("tags")
    def tags_cmd(library: Annotated[Path | None, LIBRARY_OPT] = None) -> None:
        """List the tag vocabulary and how many library dishes use each value."""
        from collections import Counter

        from feast.catalog import list_dishes
        from feast.vocab import COURSES, DERIVED, DIETS, ROLES, VIBES

        infos = [i for i in list_dishes(_roots(library)) if not i.error]
        counts: dict[str, Counter[str]] = {k: Counter() for k in (
            "course", "role", "cuisine", "kind", "main", "diet", "vibes", "uses", "effort", "time"
        )}  # fmt: skip
        for i in infos:
            for facet, values in i.facets().items():
                counts[facet].update(values)
        closed = {"course": COURSES, "role": ROLES, "diet": DIETS, "vibes": VIBES, **DERIVED}
        typer.echo(f"{len(infos)} dishes. Search with key:value, e.g. cuisine:asian -vibe:spicy\n")
        for facet, counter in counts.items():
            fixed = closed.get(facet)
            shown = (
                [f"{v}({counter[v]})" for v in fixed]
                if fixed
                else [f"{v}({n})" for v, n in counter.most_common(12)]
            )
            typer.echo(f"{facet}: " + " ".join(shown))

    @app.command("tag")
    def tag_cmd(
        dish: Annotated[str, typer.Argument(help="dish name")],
        assignments: Annotated[
            list[str] | None, typer.Argument(help="key=value[,value...] e.g. vibes=light,fresh")
        ] = None,
        add: Annotated[
            bool, typer.Option("--add", help="add to list tags instead of replacing")
        ] = False,
        remove: Annotated[bool, typer.Option("--remove", help="remove the given values")] = False,
        library: Annotated[Path, typer.Option(help="library directory")] = Path("library"),
    ) -> None:
        """Show or set a dish's tags (stored in its tracked file), e.g.
        `feast tag sesame_chicken course=main cuisine=chinese vibes=savory,crispy`."""
        from pydantic import ValidationError

        from feast.catalog import describe
        from feast.importer.library import read_tags, write_tags
        from feast.spec.schema import Tags
        from feast.vocab import FACET_ALIASES

        roots = _roots(library)
        info = describe(dish, roots)
        if info.error:
            typer.secho(info.error, fg="red", err=True)
            raise typer.Exit(1)
        current = {k: v for k, v in info.tags.model_dump().items() if v}
        if not assignments:
            typer.echo(
                yaml.safe_dump({"tags": current}, sort_keys=False, default_flow_style=None).strip()
            )
            return
        mine = read_tags(library, dish) or dict(current)  # start from what is in effect
        for item in assignments:
            key, _, value = item.partition("=")
            key = FACET_ALIASES.get(key.strip(), key.strip())
            if key not in Tags.model_fields or "=" not in item:
                typer.secho(
                    "expected key=value (an empty value clears the facet) with key in "
                    f"{list(Tags.model_fields)}: {item}",
                    fg="red",
                    err=True,
                )
                raise typer.Exit(2)
            if not value:  # `diet=` clears the facet
                mine.pop(key, None)
                continue
            values = [v.strip() for v in value.split(",") if v.strip()]
            if key in ("course", "kind"):
                mine[key] = values[0]
            else:
                old = list(mine.get(key) or [])
                mine[key] = (
                    [*old, *[v for v in values if v not in old]] if add
                    else [v for v in old if v not in values] if remove
                    else values
                )  # fmt: skip
        try:
            checked = Tags.model_validate(mine)
        except ValidationError as e:
            typer.secho(str(e.errors()[0]["msg"]), fg="red", err=True)
            raise typer.Exit(2) from e
        write_tags(library, dish, {k: v for k, v in checked.model_dump().items() if v})
        typer.echo(f"tagged {dish}: " + yaml.safe_dump(
            {k: v for k, v in checked.model_dump().items() if v}, default_flow_style=True, width=200
        ).strip())  # fmt: skip

    @app.command("tune")
    def tune_cmd(
        dish: Annotated[str, typer.Argument(help="imported dish name")],
        library: Annotated[Path, typer.Option(help="library directory")] = Path("library"),
        force: Annotated[bool, typer.Option(help="replace existing tuning")] = False,
    ) -> None:
        """Start tuning an imported dish: copy its draft steps into the tracked override file,
        where you edit durations, temperatures, parallelism (`after`) and burner sizes."""
        from feast.importer.library import imported_path, override_path

        draft = imported_path(library, dish)
        if not draft.is_file():
            typer.secho(
                f"no imported draft for '{dish}' (feast import / sync first)", fg="red", err=True
            )
            raise typer.Exit(1)
        target = override_path(library, dish)
        body = target.read_text() if target.exists() else ""
        if "steps:" in body and not force:
            typer.secho(f"{target} already has steps (use --force)", fg="red", err=True)
            raise typer.Exit(1)
        marker = "# --- end lineage"
        head, _, rest = body.partition(marker)
        keep = head + marker + rest.split("\n", 1)[0] + "\n" if marker in body else ""
        steps = yaml.safe_load(draft.read_text())["steps"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            keep
            + "# Tuned steps (edit): duration [lo, hi] minutes, `after` = predecessors, oven temp\n"
            + "# window, burner size. Vocabulary: library/README.md.\n"
            + yaml.safe_dump({"steps": {"$replace": True, **steps}}, sort_keys=False, width=100)
        )
        typer.echo(f"wrote {target}; edit it, then `feast show {dish}` and `feast check <meal>`")
