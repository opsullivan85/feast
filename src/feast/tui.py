"""Terminal UI for browsing the dish library and putting a meal together.

    uv run feast tui [meal.yaml]

Type to filter (words must all match name / title / ingredients; ``-word`` excludes), space to
pick dishes, ``s`` to change the sort, ``o`` to filter by oven use, ``c`` to check that the
selection can be cooked, ctrl+s to save it as a meal file.
"""

from __future__ import annotations

from pathlib import Path

import yaml
from rich.markup import escape
from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import DataTable, Footer, Header, Input, Static

from feast.catalog import SORTS, DishInfo, list_dishes, search
from feast.meals import build_problem, write_meal
from feast.schedule import fmt_clock
from feast.solver import Infeasible, solve
from feast.spec import ProblemError

OVEN_MODES = (None, True, False)
OVEN_LABEL = {None: "any", True: "oven", False: "no oven"}


class MealBuilder(App[None]):
    CSS = """
    #left { width: 62%; }
    #right { width: 38%; border-left: solid $primary; padding: 0 1; }
    #filter { margin: 0 0 1 0; }
    #dishes { height: 1fr; }
    #summary { height: auto; min-height: 3; border-top: solid $primary; padding: 0 1; }
    #savebox { display: none; }
    #savebox.shown { display: block; }
    """
    BINDINGS = [
        Binding("slash", "focus_filter", "Filter"),
        Binding("space", "toggle_pick", "Pick"),
        Binding("s", "cycle_sort", "Sort"),
        Binding("o", "cycle_oven", "Oven"),
        Binding("c", "check", "Check"),
        Binding("ctrl+s", "save", "Save meal"),
        Binding("escape", "escape", "Back", show=False),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, roots: list[Path], meal: Path | None = None, out_dir: Path = Path("meals")):
        super().__init__()
        self.roots = roots
        self.out_dir = out_dir
        self.infos = list_dishes(roots)
        self.by_name = {i.name: i for i in self.infos}
        self.selected: list[str] = []
        self.sort = "name"
        self.oven: bool | None = None
        self.status = ""
        if meal is not None:
            data = yaml.safe_load(meal.read_text()) or {}
            dishes = data.get("dishes") or []
            names = (
                list(dishes)
                if isinstance(dishes, dict)
                else [d if isinstance(d, str) else next(iter(d)) for d in dishes]
            )
            self.selected = [n for n in names if n in self.by_name]

    # ---- layout --------------------------------------------------------------------------
    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal():
            with Vertical(id="left"):
                yield Input(
                    placeholder="chicken -rice cuisine:asian vibe:light role:protein  (/ to focus)",
                    id="filter",
                )
                yield DataTable(id="dishes", cursor_type="row", zebra_stripes=True)
                yield Input(placeholder="meal name, Enter to save, Esc to cancel", id="savebox")
                yield Static(id="summary")
            yield Static(id="right")
        yield Footer()

    def on_mount(self) -> None:
        self.title = "feast: build a meal"
        table = self.query_one("#dishes", DataTable)
        table.add_columns("", "dish", "title", "course", "cuisine", "hands-on", "total", "oven")
        self.refresh_table()
        table.focus()

    # ---- table ---------------------------------------------------------------------------
    def matching(self) -> list[DishInfo]:
        query = self.query_one("#filter", Input).value
        return search(self.infos, query, oven=self.oven, sort=self.sort)

    def refresh_table(self) -> None:
        table = self.query_one("#dishes", DataTable)
        keep = self.current_name()
        table.clear()
        for i in self.matching():
            temp = f"{i.oven_temp[0]}-{i.oven_temp[1]}F" if i.oven_temp else "-"
            table.add_row(
                "✓" if i.name in self.selected else " ",
                i.name,
                i.title[:30],
                i.tags.course or "-",
                ",".join(i.tags.cuisine) or "-",
                f"{i.active_min}m",
                f"{i.total_min}m",
                temp,
                key=i.name,
            )
        if keep and keep in [i.name for i in self.matching()]:
            table.move_cursor(row=table.get_row_index(keep))
        self.query_one(
            "#dishes", DataTable
        ).border_title = (
            f"sort: {self.sort} | oven: {OVEN_LABEL[self.oven]} | {table.row_count} dishes"
        )
        self.update_summary()
        self.update_detail()

    def current_name(self) -> str | None:
        table = self.query_one("#dishes", DataTable)
        if table.row_count == 0:
            return None
        try:
            return str(table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value)
        except Exception:  # empty table / cursor out of range
            return None

    # ---- panes ---------------------------------------------------------------------------
    def update_detail(self) -> None:
        name = self.current_name()
        right = self.query_one("#right", Static)
        if name is None:
            right.update("(no dish)")
            return
        i = self.by_name[name]
        if i.error or i.dish is None:
            right.update(f"[red]{escape(i.error)}[/]")
            return
        lines = [f"[b]{escape(i.title)}[/b]", f"[dim]{escape(i.url or 'hand-written')}[/dim]", ""]
        t = i.tags
        tag_rows = [
            ("course", t.course), ("role", ", ".join(t.role)), ("cuisine", ", ".join(t.cuisine)),
            ("kind", t.kind), ("main", ", ".join(t.main)), ("diet", ", ".join(t.diet)),
            ("vibes", ", ".join(t.vibes)),
        ]  # fmt: skip
        shown = [f"{k}: {escape(v)}" for k, v in tag_rows if v]
        if shown:
            lines += ["[b]Tags[/b]", *[f"  {x}" for x in shown], ""]
        lines.append("[b]Ingredients[/b]")
        lines += [f"  {escape(x)}" for x in i.ingredients] or ["  (none recorded)"]
        lines += ["", "[b]Steps[/b]"]
        for sname, st in i.dish.steps.items():
            res = ""
            if st.oven:
                res = f" oven {st.oven.temp[0]}-{st.oven.temp[1]}F"
            elif st.burner:
                res = f" {st.burner.value} burner"
            opt = " (optional)" if st.optional else ""
            lines.append(
                f"  {escape(sname)}{opt}: {st.duration[0]}-{st.duration[1]}m {st.step_class}{res}"
            )
        right.update("\n".join(lines))

    def update_summary(self) -> None:
        picked = [self.by_name[n] for n in self.selected]
        if not picked:
            body = "[dim]Nothing picked yet: space toggles the highlighted dish.[/dim]"
        else:
            active = sum(i.active_min for i in picked)
            temps = [t for i in picked if i.oven_temp for t in i.oven_temp]
            racks = sum(i.oven_slots for i in picked)
            oven = (
                f"{min(temps)}-{max(temps)}F, {racks} rack-slots in total" if temps else "no oven"
            )
            body = (
                f"[b]{len(picked)} picked:[/b] {', '.join(self.selected)}\n"
                f"hands-on {active} min total | oven {oven}"
            )
        if self.status:
            body += f"\n{self.status}"
        self.query_one("#summary", Static).update(body)

    # ---- events --------------------------------------------------------------------------
    @on(Input.Changed, "#filter")
    def _filter_changed(self) -> None:
        self.refresh_table()

    @on(DataTable.RowHighlighted)
    def _row_changed(self) -> None:
        self.update_detail()

    @on(Input.Submitted, "#filter")
    def _filter_submitted(self) -> None:
        self.query_one("#dishes", DataTable).focus()

    @on(Input.Submitted, "#savebox")
    def _save_submitted(self, event: Input.Submitted) -> None:
        name = event.value.strip().replace(" ", "_")
        box = self.query_one("#savebox", Input)
        if not name:
            return
        try:
            path = write_meal(name, self.selected, self.roots, out_dir=self.out_dir)
        except ProblemError as e:
            self.status = f"[red]{escape(str(e))}[/]"
        else:
            self.status = f"[green]wrote {path}[/]"
            box.remove_class("shown")
            box.value = ""
            self.query_one("#dishes", DataTable).focus()
        self.update_summary()

    # ---- actions -------------------------------------------------------------------------
    def action_focus_filter(self) -> None:
        self.query_one("#filter", Input).focus()

    def action_toggle_pick(self) -> None:
        if self.focused is not self.query_one("#dishes", DataTable):
            return
        name = self.current_name()
        if name is None:
            return
        if name in self.selected:
            self.selected.remove(name)
        else:
            self.selected.append(name)
        self.status = ""
        table = self.query_one("#dishes", DataTable)
        table.update_cell(name, table.ordered_columns[0].key, "✓" if name in self.selected else " ")
        self.update_summary()

    def action_cycle_sort(self) -> None:
        self.sort = SORTS[(SORTS.index(self.sort) + 1) % len(SORTS)]
        self.refresh_table()

    def action_cycle_oven(self) -> None:
        self.oven = OVEN_MODES[(OVEN_MODES.index(self.oven) + 1) % len(OVEN_MODES)]
        self.refresh_table()

    def action_save(self) -> None:
        if not self.selected:
            self.status = "[yellow]pick some dishes first[/]"
            self.update_summary()
            return
        box = self.query_one("#savebox", Input)
        box.add_class("shown")
        box.focus()

    def action_escape(self) -> None:
        box = self.query_one("#savebox", Input)
        box.remove_class("shown")
        self.query_one("#dishes", DataTable).focus()

    def action_check(self) -> None:
        if not self.selected:
            self.status = "[yellow]pick some dishes first[/]"
            self.update_summary()
            return
        self.status = "[dim]checking...[/dim]"
        self.update_summary()
        self.run_worker(self._check, thread=True, exclusive=True)

    def _check(self) -> None:
        try:
            problem = build_problem(self.selected, self.roots, meal_dir=self.out_dir)
            problem = problem.model_copy(update={"chef_planning": "after"})
            solve(problem, time_limit=8, assign=False)
            msg = f"[green]OK: can be ready by {fmt_clock(problem.serve_at)}[/]"
        except (ProblemError, Infeasible) as e:
            msg = f"[red]{escape(str(e).splitlines()[0])}[/]"
        self.call_from_thread(self._set_status, msg)

    def _set_status(self, msg: str) -> None:
        self.status = msg
        self.update_summary()


def run(roots: list[Path], meal: Path | None = None) -> None:
    MealBuilder(roots, meal).run()
