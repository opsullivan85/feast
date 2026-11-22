"""Write a solved schedule to disk: JSON, checklist, the 3-page PDF and per-page PNGs."""

from __future__ import annotations

from pathlib import Path

from matplotlib.backends.backend_pdf import PdfPages

from feast.render import checklist, plot_chefs, plot_gantt, plot_resources
from feast.schedule import Schedule


def write_outputs(schedule: Schedule, out: Path, *, bw: bool = False) -> Path:
    """Write everything into ``out``; returns the PDF path."""
    out.mkdir(parents=True, exist_ok=True)
    suffix = "_bw" if bw else ""
    (out / "schedule.json").write_text(schedule.to_json())
    (out / "checklist.txt").write_text(checklist(schedule))
    figs = [
        plot_gantt(schedule, bw=bw),
        plot_chefs(schedule, bw=bw),
        plot_resources(schedule, bw=bw),
    ]
    pdf_path = out / f"schedule{suffix}.pdf"
    with PdfPages(pdf_path) as pdf:
        for fig in figs:
            pdf.savefig(fig)
    for name, fig in zip(("schedule", "chefs", "resources"), figs, strict=True):
        fig.savefig(out / f"{name}{suffix}.png", dpi=200)
    return pdf_path
