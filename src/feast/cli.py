"""Command line interface: ``feast solve problem.yaml``."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from matplotlib.backends.backend_pdf import PdfPages

from feast.render import checklist, plot_chefs, plot_gantt
from feast.schedule import fmt_clock
from feast.solver import Infeasible, solve
from feast.spec import ProblemError, load_problem

app = typer.Typer(add_completion=False, help="Declarative kitchen scheduler.")


@app.callback()
def _main() -> None:
    """Declarative kitchen scheduler."""


@app.command("solve")
def solve_cmd(
    problem_file: Annotated[Path, typer.Argument(help="YAML problem definition")],
    out: Annotated[Path, typer.Option(help="output directory")] = Path("out"),
    bw: Annotated[bool, typer.Option(help="black & white output for printing")] = False,
    time_limit: Annotated[float, typer.Option(help="solver time limit (s)")] = 30.0,
    seed: Annotated[int, typer.Option(help="solver random seed")] = 0,
) -> None:
    """Solve a problem file and write schedule.json, schedule.pdf/png and checklist.txt."""
    try:
        problem = load_problem(problem_file)
    except ProblemError as e:
        typer.secho(f"Invalid problem file:\n{e}", fg="red", err=True)
        raise typer.Exit(2) from e
    try:
        schedule = solve(problem, time_limit=time_limit, seed=seed)
    except Infeasible as e:
        typer.secho(str(e), fg="red", err=True)
        raise typer.Exit(1) from e

    out.mkdir(parents=True, exist_ok=True)
    suffix = "_bw" if bw else ""
    (out / "schedule.json").write_text(schedule.to_json())
    (out / "checklist.txt").write_text(checklist(schedule))
    figs = [plot_gantt(schedule, bw=bw), plot_chefs(schedule, bw=bw)]
    with PdfPages(out / f"schedule{suffix}.pdf") as pdf:
        for fig in figs:
            pdf.savefig(fig)
    figs[0].savefig(out / f"schedule{suffix}.png", dpi=200)

    typer.echo(f"{schedule.status}: all dishes ready for {fmt_clock(schedule.serve_at)}")
    typer.echo("cost breakdown: " + ", ".join(f"{k}={v:g}" for k, v in schedule.objective.items()))
    typer.echo(f"wrote {out}/ (schedule.json, checklist.txt, schedule{suffix}.pdf/png)")
