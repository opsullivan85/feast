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
