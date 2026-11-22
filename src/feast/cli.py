"""Command line interface: ``feast solve problem.yaml``."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from matplotlib.backends.backend_pdf import PdfPages

from feast.render import checklist, plot_chefs, plot_gantt, plot_resources
from feast.schedule import fmt_clock
from feast.solver import Infeasible, solve
from feast.spec import ProblemError, load_problem

app = typer.Typer(add_completion=False, help="Declarative kitchen scheduler.")


@app.callback()
def _main() -> None:
    """Declarative kitchen scheduler."""


@app.command("library")
def library_cmd(
    library: Annotated[Path | None, typer.Option(help="library directory")] = None,
) -> None:
    """List the kitchens, chefs and dishes available to meal files."""
    from feast.spec.compose import KINDS, available, library_roots

    roots = library_roots(Path("meals") / "x.yaml", library)
    for kind in KINDS:
        names = available(roots, kind)
        typer.echo(f"{KINDS[kind]}: " + (", ".join(names) if names else "(none)"))


@app.command("import")
def import_cmd(
    url: Annotated[str, typer.Argument(help="recipe page URL")],
    name: Annotated[str | None, typer.Option(help="dish name (default: from the title)")] = None,
    html: Annotated[
        Path | None, typer.Option(help="read this saved page instead of fetching")
    ] = None,
    library: Annotated[Path, typer.Option(help="library directory")] = Path("library"),
    force: Annotated[bool, typer.Option(help="overwrite an existing imported dish")] = False,
) -> None:
    """Import a web recipe as a draft dish in library/imported/dishes/ (git-ignored)."""
    import yaml

    from feast.importer import fetch_recipe, recipe_to_dish
    from feast.importer.convert import slugify
    from feast.spec.schema import Dish

    try:
        raw = fetch_recipe(url, html)
        dish = recipe_to_dish(raw)
        Dish.model_validate(dish)
    except ProblemError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(1) from e
    dish_name = name or slugify(raw.title)
    target = library / "imported" / "dishes" / f"{dish_name}.yaml"
    if target.exists() and not force:
        typer.secho(f"{target} exists (use --force to overwrite)", fg="red", err=True)
        raise typer.Exit(1)
    target.parent.mkdir(parents=True, exist_ok=True)
    header = (
        f"# Imported from {url}\n"
        "# DRAFT: steps are a sequential chain guessed from the instructions. Check durations,\n"
        "# temperatures and burner sizes, and make independent prep steps parallel.\n"
    )
    target.write_text(header + yaml.safe_dump(dish, sort_keys=False, width=100, allow_unicode=True))
    typer.echo(
        f"wrote {target}  ({len(dish['steps'])} steps, {len(dish['ingredients'])} ingredients)"
    )
    typer.echo(f"use it in a meal file as:  dishes: [{dish_name}]")


@app.command("shopping")
def shopping_cmd(
    problem_file: Annotated[Path, typer.Argument(help="meal YAML")],
    library: Annotated[Path | None, typer.Option(help="library directory")] = None,
    scale: Annotated[float, typer.Option(help="multiply every quantity")] = 1.0,
    out: Annotated[Path | None, typer.Option(help="write to this file instead of stdout")] = None,
) -> None:
    """Print the combined shopping list for a meal."""
    from feast.importer import shopping_list

    try:
        problem = load_problem(problem_file, library)
    except ProblemError as e:
        typer.secho(f"Invalid problem file:\n{e}", fg="red", err=True)
        raise typer.Exit(2) from e
    text = shopping_list(problem, scale)
    if out:
        out.write_text(text)
        typer.echo(f"wrote {out}")
    else:
        typer.echo(text, nl=False)


@app.command("solve")
def solve_cmd(
    problem_file: Annotated[Path, typer.Argument(help="meal YAML (see meals/)")],
    library: Annotated[Path | None, typer.Option(help="library directory")] = None,
    out: Annotated[Path, typer.Option(help="output directory")] = Path("out"),
    bw: Annotated[bool, typer.Option(help="black & white output for printing")] = False,
    time_limit: Annotated[float, typer.Option(help="solver time limit (s)")] = 30.0,
    seed: Annotated[int, typer.Option(help="solver random seed")] = 0,
    chef_planning: Annotated[
        str | None,
        typer.Option(help="'joint' (best, slower) or 'after' (fast); default: from file"),
    ] = None,
) -> None:
    """Solve a problem file; write schedule.json, checklist.txt and a 3-page schedule.pdf + PNGs."""
    try:
        problem = load_problem(problem_file, library)
    except ProblemError as e:
        typer.secho(f"Invalid problem file:\n{e}", fg="red", err=True)
        raise typer.Exit(2) from e
    if chef_planning:
        if chef_planning not in ("joint", "after"):
            typer.secho("--chef-planning must be 'joint' or 'after'", fg="red", err=True)
            raise typer.Exit(2)
        problem = problem.model_copy(update={"chef_planning": chef_planning})
    try:
        schedule = solve(problem, time_limit=time_limit, seed=seed)
    except Infeasible as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(1) from e

    out.mkdir(parents=True, exist_ok=True)
    suffix = "_bw" if bw else ""
    (out / "schedule.json").write_text(schedule.to_json())
    (out / "checklist.txt").write_text(checklist(schedule))
    figs = [
        plot_gantt(schedule, bw=bw),
        plot_chefs(schedule, bw=bw),
        plot_resources(schedule, bw=bw),
    ]
    with PdfPages(out / f"schedule{suffix}.pdf") as pdf:
        for fig in figs:
            pdf.savefig(fig)
    for name, fig in zip(("schedule", "chefs", "resources"), figs, strict=True):
        fig.savefig(out / f"{name}{suffix}.png", dpi=200)

    typer.echo(f"{schedule.status}: all dishes ready for {fmt_clock(schedule.serve_at)}")
    for chef, sw in schedule.chef_switches().items():
        typer.echo(f"  {chef}: {sw['class']} task-type switches, {sw['dish']} dish switches")
    for note in schedule.notes:
        typer.secho(f"note: {note}", fg="yellow")
    typer.echo("cost breakdown: " + ", ".join(f"{k}={v:g}" for k, v in schedule.objective.items()))
    typer.echo(f"wrote {out}/ (schedule.json, checklist.txt, schedule{suffix}.pdf, per-page PNGs)")
