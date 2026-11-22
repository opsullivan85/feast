"""Terminal UI for browsing the dish library and putting a meal together.

    uv run feast tui [meal.yaml]

Type to filter (words must all match name / title / ingredients / tags; ``-word`` excludes,
``key:value`` filters a facet), space to pick dishes, ``s`` to change the sort, ``o`` to filter
by oven use, ``c`` to check that the selection can be cooked, ``p`` for the shopping list, ``r`` to
run the solver (writes out/<meal>/ and shows the checklist), ``d`` back to the dish detail,
ctrl+s to save it as a meal file.

Vim keys work too: ``j``/``k`` move, ``gg``/``G`` jump to the top/bottom, ctrl+d / ctrl+u
half pages, ``J``/``K`` scroll the detail pane, ``/`` filters (Esc returns to the list), ``x``
picks, and ``:`` opens a command line: ``:w [name]`` save, ``:q`` quit, ``:wq [name]``,
``:check``, ``:shop``, ``:solve [seconds]``, ``:scale 1.5``, ``:detail``,
``:sort name|active|total|temp``, ``:oven any|oven|none``, ``:clear``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from rich.markup import escape
from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    Select,
    SelectionList,
    Static,
)

from feast.catalog import SORTS, DishInfo, list_dishes, search
from feast.importer.shopping import shopping_list
from feast.meals import build_problem, write_meal
from feast.outputs import write_outputs
from feast.render import checklist
from feast.schedule import fmt_clock
from feast.solver import Infeasible, solve
from feast.spec import ProblemError
from feast.spec.compose import available, find_defaults
from feast.spec.schema import Problem
from feast.times import ASAP, parse_clock, parse_relative

# (column label, the sort that orders by it; "" = not sortable)
COLUMNS = (
    ("", ""), ("dish", "name"), ("title", ""), ("course", ""), ("cuisine", ""),
    ("hands-on", "active"), ("total", "total"), ("oven", "temp"),
)  # fmt: skip
SORT_LABEL = {
    "name": "dish name",
    "active": "hands-on time",
    "total": "total time",
    "temp": "oven temperature",
}


def check_time(text: str, *, finish: bool = False) -> str:
    """Validate a start / finish entry (raises ProblemError); returns it trimmed."""
    text = text.strip()
    if finish and (text.lower() == ASAP or parse_relative(text) is not None):
        return text
    parse_clock(text)
    return text


@dataclass
class Settings:
    """Kitchen, cooks and times used when checking and solving (start from feast.yaml)."""

    kitchen: str | None = None
    chefs: list[str] | None = None
    start: str = "18:00"
    serve: str = "asap"

    def overrides(self) -> dict[str, Any]:
        return {
            "kitchen": self.kitchen,
            "chefs": self.chefs,
            "earliest_start": self.start,
            "serve_at": self.serve,
        }

    def describe(self) -> str:
        finish = "as soon as possible" if self.serve.lower() == ASAP else self.serve
        cooks = ", ".join(self.chefs) if self.chefs else "default cooks"
        return (
            f"{self.kitchen or 'default kitchen'} | {cooks} | start {self.start} -> finish {finish}"
        )


class SettingsScreen(ModalScreen[Settings | None]):
    """Pick the kitchen, the cooks and the start / finish times before solving."""

    BINDINGS = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    SettingsScreen { align: center middle; }
    #dialog { width: 64; height: auto; max-height: 90%; border: thick $primary;
              background: $surface; padding: 1 2; }
    #dialog SelectionList { height: 7; }
    #error { color: $error; height: auto; }
    #buttons { height: 3; margin-top: 1; }
    """

    def __init__(self, settings: Settings, kitchens: list[str], chefs: list[str]):
        super().__init__()
        self.settings = settings
        self.kitchens = kitchens
        self.chefs = chefs

    def compose(self) -> ComposeResult:
        s = self.settings
        with Vertical(id="dialog"):
            yield Label("[b]Solve settings[/b]")
            yield Label("Kitchen")
            yield Select(
                [(k, k) for k in self.kitchens],
                value=s.kitchen if s.kitchen in self.kitchens else Select.BLANK,
                allow_blank=True,
                id="kitchen",
            )
            yield Label("Cooks (space toggles)")
            yield SelectionList[str](
                *[(c, c, c in (s.chefs or [])) for c in self.chefs], id="chefs"
            )
            yield Label("Start no earlier than (18:00, 6pm, now)")
            yield Input(s.start, id="start")
            yield Label("Finish (19:00, 7pm, +4h after the start, or asap)")
            yield Input(s.serve, id="serve")
            yield Static(id="error")
            with Horizontal(id="buttons"):
                yield Button("Solve", variant="primary", id="go")
                yield Button("Cancel", id="cancel")

    @on(Button.Pressed, "#cancel")
    def _cancel(self) -> None:
        self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)

    @on(Button.Pressed, "#go")
    def _go(self) -> None:
        self.submit()

    @on(Input.Submitted)
    def _submitted(self) -> None:
        self.submit()

    def submit(self) -> None:
        kitchen = self.query_one("#kitchen", Select).value
        chefs = list(self.query_one("#chefs", SelectionList).selected)
        error = self.query_one("#error", Static)
        try:
            start = check_time(self.query_one("#start", Input).value)
            serve = check_time(self.query_one("#serve", Input).value, finish=True)
        except ProblemError as e:
            error.update(str(e))
            return
        if not chefs:
            error.update("pick at least one cook")
            return
        self.dismiss(
            Settings(
                kitchen=None if kitchen is Select.BLANK else str(kitchen),
                chefs=chefs,
                start=start,
                serve=serve,
            )
        )


OVEN_MODES = (None, True, False)
OVEN_LABEL = {None: "any", True: "oven", False: "no oven"}


class MealBuilder(App[None]):
    CSS = """
    #left { width: 62%; }
    #rightpane { width: 38%; border-left: solid $primary; padding: 0 1; }
    #filter { margin: 0 0 1 0; }
    #dishes { height: 1fr; }
    #listbar { height: 1; color: $text-muted; }
    #summary { height: auto; min-height: 3; border-top: solid $primary; padding: 0 1; }
    #savebox, #cmdbox { display: none; }
    #savebox.shown, #cmdbox.shown { display: block; }
    """
    BINDINGS = [
        Binding("slash", "focus_filter", "Filter"),
        Binding("space", "toggle_pick", "Pick"),
        Binding("s", "cycle_sort", "Sort"),
        Binding("o", "cycle_oven", "Oven"),
        Binding("c", "check", "Check"),
        Binding("p", "shopping", "Shopping"),
        Binding("r", "solve", "Solve..."),
        Binding("R", "solve_now", "Solve", show=False),
        Binding("d", "detail", "Detail"),
        Binding("ctrl+s", "save", "Save meal"),
        Binding("escape", "escape", "Back", show=False),
        Binding("q", "quit", "Quit"),
        # vim keys
        Binding("j", "cursor(1)", show=False),
        Binding("k", "cursor(-1)", show=False),
        Binding("g", "go_top", show=False),
        Binding("G", "cursor_bottom", show=False),
        Binding("ctrl+d", "half_page(1)", show=False),
        Binding("ctrl+u", "half_page(-1)", show=False),
        Binding("ctrl+f", "half_page(2)", show=False),
        Binding("ctrl+b", "half_page(-2)", show=False),
        Binding("J", "scroll_detail(1)", show=False),
        Binding("K", "scroll_detail(-1)", show=False),
        Binding("x", "toggle_pick", show=False),
        Binding("colon", "command", ":cmd"),
    ]

    def __init__(
        self,
        roots: list[Path],
        meal: Path | None = None,
        out_dir: Path = Path("meals"),
        results_dir: Path = Path("out"),
    ):
        super().__init__()
        self.roots = roots
        self.out_dir = out_dir
        self.results_dir = results_dir
        self.infos = list_dishes(roots)
        self.by_name = {i.name: i for i in self.infos}
        self.selected: list[str] = []
        self.sort = "name"
        self.oven: bool | None = None
        self.status = ""
        self._g_pending = False
        self.pane = "detail"  # what the right-hand pane shows: detail | shopping | schedule
        self.schedule_text = ""
        self.scale = 1.0
        self.time_limit = 20.0
        self.meal_name = "tui"
        self.settings = self._initial_settings(meal)
        if meal is not None:
            self.meal_name = meal.stem
            data = yaml.safe_load(meal.read_text()) or {}
            dishes = data.get("dishes") or []
            names = (
                list(dishes)
                if isinstance(dishes, dict)
                else [d if isinstance(d, str) else next(iter(d)) for d in dishes]
            )
            self.selected = [n for n in names if n in self.by_name]

    def _initial_settings(self, meal: Path | None) -> Settings:
        """From feast.yaml, then the meal file (if one was given) on top."""
        data: dict[str, Any] = {}
        defaults = find_defaults((meal or self.out_dir / "x.yaml").resolve())
        if defaults:
            data.update(yaml.safe_load(defaults.read_text()) or {})
        if meal is not None:
            data.update(yaml.safe_load(meal.read_text()) or {})
        chefs = data.get("chefs")
        return Settings(
            kitchen=data["kitchen"] if isinstance(data.get("kitchen"), str) else None,
            chefs=list(chefs)
            if isinstance(chefs, list) and all(isinstance(c, str) for c in chefs)
            else None,
            start=str(data.get("earliest_start", "18:00")),
            serve=str(data.get("serve_at", ASAP)),
        )

    # ---- layout --------------------------------------------------------------------------
    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal():
            with Vertical(id="left"):
                yield Input(
                    placeholder="chicken -rice cuisine:asian vibe:light role:protein  (/ to focus)",
                    id="filter",
                )
                yield Static(id="listbar")
                yield DataTable(id="dishes", cursor_type="row", zebra_stripes=True)
                yield Input(placeholder="meal name, Enter to save, Esc to cancel", id="savebox")
                yield Input(
                    placeholder=":w name | :q | :check | :sort active | :oven none | :clear",
                    id="cmdbox",
                )
                yield Static(id="summary")
            with VerticalScroll(id="rightpane"):
                yield Static(id="right")
        yield Footer()

    def on_mount(self) -> None:
        self.title = "feast: build a meal"
        table = self.query_one("#dishes", DataTable)
        self.refresh_table()
        table.focus()

    # ---- table ---------------------------------------------------------------------------
    def matching(self) -> list[DishInfo]:
        query = self.query_one("#filter", Input).value
        return search(self.infos, query, oven=self.oven, sort=self.sort)

    def refresh_table(self) -> None:
        table = self.query_one("#dishes", DataTable)
        keep = self.current_name()
        table.clear(columns=True)
        # the sorted column carries a marker, so the header itself says what we sort by
        for label, sort_key in COLUMNS:
            table.add_column(f"{label} ▲" if sort_key == self.sort else label)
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
        query = self.query_one("#filter", Input).value.strip()
        bar = (
            f"sorted by [b]{SORT_LABEL[self.sort]}[/b] ▲ (s: next) | "
            f"oven: [b]{OVEN_LABEL[self.oven]}[/b] (o) | {table.row_count} dishes"
        )
        if query:
            bar += f" | filter: [b]{escape(query)}[/b]"
        self.query_one("#listbar", Static).update(bar)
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
        right = self.query_one("#right", Static)
        pane = self.query_one("#rightpane", VerticalScroll)
        if self.pane == "shopping":
            pane.border_title = f"shopping list (x{self.scale:g}), d: back"
            right.update(escape(self._shopping_text()))
            return
        if self.pane == "schedule":
            pane.border_title = f"schedule: {self.results_dir}/{self.meal_name}/, d: back"
            right.update(escape(self.schedule_text))
            return
        pane.border_title = "dish"
        name = self.current_name()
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
        body += f"\n[dim]{escape(self.settings.describe())}  (r: change)[/dim]"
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
        self.save_meal(event.value)

    @on(Input.Submitted, "#cmdbox")
    def _command_submitted(self, event: Input.Submitted) -> None:
        box = self.query_one("#cmdbox", Input)
        box.remove_class("shown")
        box.value = ""
        self.query_one("#dishes", DataTable).focus()
        self.run_command(event.value)

    def save_meal(self, raw_name: str, *, then_quit: bool = False) -> None:
        name = raw_name.strip().replace(" ", "_")
        box = self.query_one("#savebox", Input)
        if not name:
            return
        try:
            path = write_meal(name, self.selected, self.roots, out_dir=self.out_dir)
        except ProblemError as e:
            self.status = f"[red]{escape(str(e))}[/]"
        else:
            self.status = f"[green]wrote {path}[/]"
            self.meal_name = name
            box.remove_class("shown")
            box.value = ""
            self.query_one("#dishes", DataTable).focus()
            if then_quit:
                self.exit()
        self.update_summary()

    def run_command(self, text: str) -> None:
        """The ``:`` command line (vim style)."""
        cmd, _, arg = text.strip().lstrip(":").partition(" ")
        arg = arg.strip()
        if cmd in ("q", "quit", "q!"):
            self.exit()
        elif cmd in ("w", "write", "wq", "x"):
            if not self.selected:
                self.status = "[yellow]pick some dishes first[/]"
                self.update_summary()
            elif arg:
                self.save_meal(arg, then_quit=cmd in ("wq", "x"))
            else:
                self.action_save()
        elif cmd in ("c", "check"):
            self.action_check()
        elif cmd in ("shop", "shopping"):
            self.action_shopping()
        elif cmd == "solve":
            try:
                self.time_limit = float(arg) if arg else self.time_limit
            except ValueError:
                self.status = f"[red]:solve takes seconds, not {escape(arg)}[/]"
                self.update_summary()
                return
            self.solve_now()
        elif cmd == "set":
            self.apply_settings(arg)
        elif cmd == "scale":
            try:
                self.scale = float(arg)
            except ValueError:
                self.status = "[red]:scale takes a number, e.g. :scale 1.5[/]"
                self.update_summary()
                return
            self.update_detail()
        elif cmd == "detail":
            self.action_detail()
        elif cmd == "sort" and arg in SORTS:
            self.sort = arg
            self.refresh_table()
        elif cmd == "oven" and arg in ("any", "oven", "none"):
            self.oven = {"any": None, "oven": True, "none": False}[arg]
            self.refresh_table()
        elif cmd in ("clear", "noh", "nohl"):
            self.query_one("#filter", Input).value = ""
        else:
            self.status = f"[red]unknown command: {escape(text.strip())}[/]"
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
        if self.pane == "schedule":  # the solved schedule no longer matches the picks
            self.pane = "detail"
            self.status = "[dim]selection changed since the last solve[/dim]"
        self.update_summary()
        self.update_detail()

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
        self._g_pending = False
        for box_id in ("#savebox", "#cmdbox"):
            self.query_one(box_id, Input).remove_class("shown")
        self.query_one("#dishes", DataTable).focus()

    # ---- vim motions (only when the list has focus, so typing in a box still works) --------
    def _on_list(self) -> bool:
        return self.focused is self.query_one("#dishes", DataTable)

    def action_cursor(self, step: int) -> None:
        if self._on_list():
            table = self.query_one("#dishes", DataTable)
            for _ in range(abs(step)):
                table.action_cursor_down() if step > 0 else table.action_cursor_up()

    def _move_to(self, row: int) -> None:
        table = self.query_one("#dishes", DataTable)
        if table.row_count:
            table.move_cursor(row=max(0, min(row, table.row_count - 1)))

    def action_go_top(self) -> None:
        """``gg``: the first ``g`` arms it, the second one jumps."""
        if not self._on_list():
            return
        if self._g_pending:
            self._g_pending = False
            self._move_to(0)
        else:
            self._g_pending = True
            self.set_timer(0.8, self._disarm_g)

    def _disarm_g(self) -> None:
        self._g_pending = False

    def action_cursor_bottom(self) -> None:
        if self._on_list():
            self._move_to(self.query_one("#dishes", DataTable).row_count - 1)

    def action_half_page(self, direction: int) -> None:
        if not self._on_list():
            return
        table = self.query_one("#dishes", DataTable)
        page = max(1, table.size.height - 2)
        rows = (page // 2 if abs(direction) == 1 else page) * (1 if direction > 0 else -1)
        self._move_to(table.cursor_row + rows)

    def action_scroll_detail(self, direction: int) -> None:
        if self._on_list():
            pane = self.query_one("#rightpane", VerticalScroll)
            pane.scroll_relative(y=3 * direction, animate=False)

    def action_command(self) -> None:
        if self._on_list():
            box = self.query_one("#cmdbox", Input)
            box.add_class("shown")
            box.focus()

    # ---- shopping list and solving ---------------------------------------------------------
    def _problem(self) -> Problem:
        problem = build_problem(
            self.selected, self.roots, meal_dir=self.out_dir, overrides=self.settings.overrides()
        )
        return problem.model_copy(update={"name": self.meal_name.replace("_", " ").title()})

    def _shopping_text(self) -> str:
        if not self.selected:
            return "Pick some dishes first (space or x)."
        try:
            return shopping_list(self._problem(), self.scale)
        except ProblemError as e:
            return str(e)

    def action_shopping(self) -> None:
        self.pane = "shopping"
        self.update_detail()

    def apply_settings(self, text: str) -> None:
        """``:set kitchen=big chefs=owen,selina start=6pm serve=asap`` (``:set asap`` too)."""
        new = Settings(**vars(self.settings))
        try:
            for word in text.split():
                key, _, value = word.partition("=")
                if word.lower() == ASAP:
                    key, value = "serve", ASAP
                if key == "kitchen" and value in available(self.roots, "kitchen"):
                    new.kitchen = value
                elif key in ("chefs", "cooks"):
                    names = [c for c in value.split(",") if c]
                    unknown = [c for c in names if c not in available(self.roots, "chef")]
                    if unknown or not names:
                        raise ProblemError(f"unknown cook {unknown or value!r}")
                    new.chefs = names
                elif key == "start":
                    new.start = check_time(value)
                elif key in ("serve", "finish", "end"):
                    new.serve = check_time(value, finish=True)
                else:
                    raise ProblemError(f"can't set '{word}'")
        except ProblemError as e:
            self.status = f"[red]{escape(str(e))}[/]"
        else:
            self.settings = new
            self.status = "[green]settings updated[/]"
        self.update_summary()

    def action_detail(self) -> None:
        self.pane = "detail"
        self.update_detail()

    def action_solve(self) -> None:
        """``r``: confirm the kitchen, cooks and times, then solve."""
        if not self.selected:
            self.status = "[yellow]pick some dishes first[/]"
            self.update_summary()
            return
        self.push_screen(
            SettingsScreen(
                self.settings, available(self.roots, "kitchen"), available(self.roots, "chef")
            ),
            self._settings_chosen,
        )

    def _settings_chosen(self, result: Settings | None) -> None:
        if result is not None:
            self.settings = result
            self.solve_now()

    def action_solve_now(self) -> None:
        """``R``: solve with the current settings, no dialog."""
        self.solve_now()

    def solve_now(self) -> None:
        if not self.selected:
            self.status = "[yellow]pick some dishes first[/]"
            self.update_summary()
            return
        self.status = f"[dim]solving (up to {self.time_limit:g}s)...[/dim]"
        self.update_summary()
        self.run_worker(self._solve, thread=True, exclusive=True, group="solve")

    def _solve(self) -> None:
        try:
            problem = self._problem()
            schedule = solve(problem, time_limit=self.time_limit)
            out = self.results_dir / self.meal_name
            pdf = write_outputs(schedule, out)
            (out / "shopping.txt").write_text(shopping_list(problem, self.scale))
            lines = [
                f"{schedule.status}: ready for {fmt_clock(schedule.serve_at)}",
                *[f"note: {n}" for n in schedule.notes],
                "",
                checklist(schedule),
            ]
            msg = f"[green]solved: wrote {pdf}[/]"
            text = "\n".join(lines)
        except (ProblemError, Infeasible) as e:
            msg, text = f"[red]{escape(str(e).splitlines()[0])}[/]", ""
        self.call_from_thread(self._solved, msg, text)

    def _solved(self, msg: str, text: str) -> None:
        self.status = msg
        if text:
            self.schedule_text = text
            self.pane = "schedule"
        self.update_summary()
        self.update_detail()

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
            problem = self._problem().model_copy(update={"chef_planning": "after"})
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
