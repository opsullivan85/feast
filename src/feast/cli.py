"""Command line interface: ``feast solve problem.yaml``."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from feast.cli_browse import (
    ASAP_OPT,
    CHEFS_OPT,
    KITCHEN_OPT,
    SERVE_OPT,
    START_OPT,
    time_overrides,
)
from feast.cli_browse import register as register_browse
from feast.outputs import write_outputs
from feast.schedule import fmt_clock
from feast.solver import Infeasible, solve
from feast.spec import ProblemError, load_problem

app = typer.Typer(add_completion=False, help="Declarative kitchen scheduler.")
register_browse(app)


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
    record: Annotated[bool, typer.Option(help="write lineage into the tracked dish file")] = True,
) -> None:
    """Import a web recipe as a draft dish in library/imported/dishes/ (git-ignored).

    The provenance block (URL, time, hashes, tool versions) is also written to the tracked
    library/overrides/dishes/<name>.yaml, so `feast sync` can rebuild the draft elsewhere."""
    from feast.importer.library import import_dish

    try:
        target, _, dish = import_dish(
            url, library, name=name, html=html, force=force, record=record
        )
    except ProblemError as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(1) from e
    typer.echo(
        f"wrote {target}  ({len(dish['steps'])} steps, {len(dish['ingredients'])} ingredients)"
    )
    typer.echo(f"use it in a meal file as:  dishes: [{target.stem}]")


@app.command("sync")
def sync_cmd(
    library: Annotated[Path, typer.Option(help="library directory")] = Path("library"),
    refresh: Annotated[
        bool, typer.Option(help="re-fetch everything, report changed sources")
    ] = False,
    force: Annotated[bool, typer.Option(help="also overwrite hand-edited imported files")] = False,
) -> None:
    """Import every recipe whose tracked dish file records a source URL and you don't have yet."""
    from feast.importer.library import sync

    results = sync(library, refresh=refresh, force=force)
    for name, what in results:
        typer.echo(f"  {name:<24} {what}")
    if any(w.startswith("FAILED") for _, w in results):
        raise typer.Exit(1)


@app.command("lineage")
def lineage_cmd(
    problem_file: Annotated[Path, typer.Argument(help="meal YAML")],
    library: Annotated[Path | None, typer.Option(help="library directory")] = None,
) -> None:
    """Where each dish in a meal came from: source URL, import time, tooling, tuning."""
    import yaml

    from feast.importer.library import lineage
    from feast.spec.compose import library_roots

    roots = library_roots(problem_file, library)
    entries = yaml.safe_load(problem_file.read_text()).get("dishes") or []
    names = (
        list(entries)
        if isinstance(entries, dict)
        else [e if isinstance(e, str) else next(iter(e)) for e in entries]
    )
    for n in names:
        try:
            ln = lineage(n, roots)
        except ProblemError as e:
            typer.secho(f"{n}: {e}", fg="red")
            continue
        if ln.tracked:
            typer.echo(f"{n}: hand-written ({ln.path})")
        else:
            typer.echo(f"{n}: {ln.url}")
            typer.echo(f"    imported {ln.retrieved_at} by {ln.importer}")
            if ln.stale:
                typer.secho(
                    "    tuned against an older draft (the import changed); re-check the tuning",
                    fg="yellow",
                )
            if ln.edited:
                typer.secho("    imported file was edited by hand after generation", fg="yellow")
        if ln.override_keys is not None:
            keys = [k for k in ln.override_keys if k != "steps.$replace"]
            typer.echo(f"    tuned by {ln.override}: {', '.join(keys) or '(empty)'}")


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
    start: Annotated[str | None, START_OPT] = None,
    serve: Annotated[str | None, SERVE_OPT] = None,
    asap: Annotated[bool, ASAP_OPT] = False,
    kitchen: Annotated[str | None, KITCHEN_OPT] = None,
    chefs: Annotated[str | None, CHEFS_OPT] = None,
) -> None:
    """Solve a problem file; write schedule.json, checklist.txt and a 3-page schedule.pdf + PNGs.

    Times: `--serve 7pm` fixes the finish (the usual dinner); `--start 6pm --asap` starts at 6
    and finds the earliest the meal can be done. `--kitchen` / `--chefs` swap the setup."""
    try:
        problem = load_problem(
            problem_file, library, time_overrides(start, serve, asap, kitchen, chefs)
        )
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

    write_outputs(schedule, out, bw=bw)
    suffix = "_bw" if bw else ""

    typer.echo(f"{schedule.status}: all dishes ready for {fmt_clock(schedule.serve_at)}")
    for chef, sw in schedule.chef_switches().items():
        typer.echo(f"  {chef}: {sw['class']} task-type switches, {sw['dish']} dish switches")
    for note in schedule.notes:
        typer.secho(f"note: {note}", fg="yellow")
    typer.echo("cost breakdown: " + ", ".join(f"{k}={v:g}" for k, v in schedule.objective.items()))
    typer.echo(f"wrote {out}/ (schedule.json, checklist.txt, schedule{suffix}.pdf, per-page PNGs)")
