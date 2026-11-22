# feast

Declarative kitchen scheduler. Describe a **kitchen** (chefs, oven, burners, other limited
equipment) and **dishes** (DAGs of steps with duration/temperature *ranges*) in YAML; `feast`
finds a schedule with [OR-Tools CP-SAT](https://developers.google.com/optimization) so that
everything is ready at serving time.

    uv sync
    uv run feast sync                                              # first time: fetch the recipes
    uv run feast solve meals/friendsgiving.yaml --out out          # color
    uv run feast solve meals/friendsgiving.yaml --out out --bw     # printer friendly (hatched)
    uv run feast solve meals/friendsgiving.yaml --chef-planning after   # fast mode
    uv run pytest && uv run ruff check . && uv run mypy src

Outputs in `out/`: `schedule.json`, `checklist.txt` (per-chef to-do list), `schedule.pdf`
(page 1: oven dial + Gantt, page 2: chef lanes, page 3: resource timeline - what is in each
oven rack / on each burner / under the broiler; US Letter landscape) and `schedule.png`.

## Meal files and the library

A meal is a tiny file: this kitchen, these chefs, these dishes. The definitions live in
`library/` (see `library/README.md`), so you rarely touch them:

```yaml
# meals/friendsgiving.yaml
name: Friendsgiving 2026
serve_at: "19:00"
earliest_start: "14:00"
kitchen: home
chefs: [owen, selina]
dishes: [baked_spiral_ham_glazed, pumpkin_pie_classic, roasted_carrots_potatoes_onions]
# optional: tick_minutes, chef_planning, weights: {...}
```

    uv run feast library                       # what is available (kitchens, chefs, dishes)
    kitchen: {from: home, oven: {slots: 2}}    # tweak a library kitchen / chef in place
    dishes:  [baked_spiral_ham_glazed, {pumpkin_pie_classic: {hot_hold: 0}}]

Everything can also be written inline (no library needed). A dish in the library:

```yaml
# library/dishes/roasted_carrots_potatoes_onions.yaml
hot_hold: 30             # must have been heated within 30 min of serving
steps:
  chop:   {duration: [8, 12], class: chopping}               # chef: active (default)
  roast:  {duration: [55, 65], chef: start_end,              # chef only at start & end
           oven: {temp: [350, 400]}, after: [chop]}
  reheat: {duration: [10, 15], chef: start_end, optional: true,
           oven: {temp: [300, 375]}, after: [roast]}
```

| step field | meaning |
|---|---|
| `duration` | minutes: `n` or `[lo, hi]` |
| `chef` | `active` (default), `start_end`, or `none` |
| `oven` | `{slots: 1, temp: n or [lo, hi]}`; steps sharing the oven share one dial |
| `burner` | minimum size (`small`/`medium`/`large`); solver picks the burner |
| `uses` | `{pool: n}` from `kitchen.pools` |
| `after` | predecessors: `name` or `{step, min_lag, max_lag}` (`max_lag: 0` = back to back) |
| `optional` | only scheduled if needed (e.g. to satisfy `hot_hold`) |
| `class` | kind of work; chef preferences are keyed on it |

## Calibrating the default weights

`scripts/calibrate_weights.py` solves many generated meals (seeded random combinations of library
kitchens / chefs / dishes, screened to be cookable, plus a few named ones) and grades each
schedule against a rubric: valid, evenly shared work, nobody idle, calm oven dial, focused chefs,
few reheats. Quality measurements live in `feast.metrics`.

    uv run python scripts/calibrate_weights.py                        # grade the defaults
    uv run python scripts/calibrate_weights.py --scale chef_balance=2 # try a different weight
    uv run python scripts/calibrate_weights.py --sweep chef_balance,optional_step --factors 0.5,2,4

Each run takes several minutes (the solver is given `--time-limit` seconds per scenario).

The shipped defaults come from this: on two independent sets of ~30 scenarios (1-4 chefs, 1-6
racks, 3-11 dishes) the defaults score 97-99% on the rubric, i.e. valid schedules, evenly shared
work, a calm oven and few reheats. Weight changes of 2x in either direction moved the score by
only a few points, so the defaults sit in a flat, forgiving region. The sweep did show that
`chef_balance` above ~10 evens out work further and `optional_step` above ~90 trades reheats for
a busier oven dial. Results are noisy (the solver is time-limited and parallel), so judge changes
over many scenarios rather than one.

## Design

```
spec/     pydantic models + YAML loader + cross-reference validation   (the declarative input)
solver/   pass 1: timing, oven dial, burners, capacities, objectives   (CP-SAT)
                    + (joint mode) which chef does what, with context-switch costs
          pass 2: ("after" mode only) which chef does what             (never affects feasibility)
          pass 3: which oven rack / burner / pool unit each step uses  (display layout)
schedule  plain result dataclasses, JSON-serialisable
render/   gantt, chef lanes, checklist - consume a Schedule, know nothing about the solver
verify    independent constraint re-check (shares no code with the solver; used in tests)
```

Oven model: one dial value per tick, starting from ambient (so preheating emerges from the
constraints). The dial behaves like a real oven heading for a setpoint: it moves at the full
ramp rate (`up` / `down` °F/min), lands with at most one partial step, then holds for at least `min_hold` minutes (15 by
default, so no instantaneous peaks or dips). A step running in the oven needs the dial inside its
temperature window, but only after its **settle** period (`oven: {settle: 10}` minutes by default, since most food can
go in while the oven is still heating or cooling; a step can override with
`oven: {temp: [...], settle: 0}`). The window is always enforced for a step's last tick.
Soft costs (see `weights`): total dial movement (`temp_variation`), each separate adjustment
(`temp_change`), direction reversals, optional steps, time between last heating and serving,
overall span.

Chefs: each chef block (a whole `active` step, or the start / end of a `start_end` step) is
assigned to a chef. Every chef follows a single route through their blocks; each hop costs
`chef_switch_class` if the task type (`class`) changes and `chef_switch_dish` if the dish changes
(plus `chef_preference` rewards and `chef_balance`, a cost per tick of the busiest chef's attended
time that pushes toward an even split; raise it to share work more strictly). In `joint` mode the solver can
also *move* tasks to make a chef's day coherent; on the Friendsgiving example this cut task-type
switches from 13 to ~4 and dish switches from 21 to ~9 versus assigning chefs after the fact.
Joint mode keeps searching until `--time-limit`; ~10-30 s is plenty for a meal this size.

Known simplifications: the dial value applies to a whole tick; no door-open temperature drop;
chefs are interchangeable except for preferences; cleaning is not modeled.

## Start and finish times

Two ways to run a meal. A holiday cares about the **finish**: `serve_at: "19:00"` (the solver
picks when to start, no earlier than `earliest_start`). An ordinary day cares about the
**start**: `earliest_start: 6pm` and `serve_at: asap`, and the solver finds the earliest the
whole meal can be done. `feast.yaml` holds the everyday default (6pm, asap); a meal file or the
command line overrides it:

    uv run feast solve meals/friday.yaml                         # 6pm start, finish asap (feast.yaml)
    uv run feast solve meals/friendsgiving.yaml                  # fixed 7pm dinner (in the file)
    uv run feast solve meals/friday.yaml --start now --asap      # start right now
    uv run feast solve meals/friday.yaml --serve 8pm             # be done by 8, start when needed
    uv run feast solve meals/friday.yaml --start 5pm --serve +3h # a 3 hour window
    uv run feast solve meals/friday.yaml --kitchen apartment --chefs owen,alex

Times can be written `18:00`, `6pm`, `6:30pm`, `now`, or (for the finish) `+4h` / `+90m` after
the start. `--asap` searches for the shortest horizon that works (a handful of quick timing-only
solves) and then solves it properly; the schedule's notes say what it found. The same
`--start/--serve/--asap/--kitchen/--chefs` options work on `feast check`.

## Building a meal

`feast.yaml` holds the defaults (kitchen, cooks, serve time), so a meal file can be just dishes:

    uv run feast search chicken -rice --no-oven --sort active   # find dishes (-word excludes)
    uv run feast show baked_spiral_ham_glazed                  # a dish as it will be used
    uv run feast meal new friday baked_spiral_ham_glazed pumpkin_pie_classic  # writes meals/friday.yaml
    uv run feast check meals/friday.yaml                        # valid, and can a schedule exist?
    uv run feast tui                                            # browse, pick, check, save

The TUI lists every dish with hands-on / total time, oven range and burners; type to filter
(`chicken -rice`), `space` to pick, `s` to sort, `o` to filter by oven use, `c` to check the
selection, `p` for the combined shopping list (`:scale 1.5` to scale it), `r` to pick the kitchen,
cooks and start/finish times in a dialog and run the solver (`R` re-runs with the current
settings; `:set kitchen=big chefs=owen,alex start=5pm serve=asap` changes them; writes `out/<meal>/` with the PDF, PNGs, checklist and shopping list, and shows the checklist
in the right pane; `:solve 60` sets the time limit), `d` back to the dish detail, `ctrl+s` to
save a meal file.

Vim keys work too: `j`/`k`, `gg`/`G`, `ctrl+d`/`ctrl+u`, `x` to pick, `/` to filter (`Esc` goes
back to the list), `J`/`K` to scroll the detail pane, and a `:` command line (`:w [name]`,
`:q`, `:wq [name]`, `:check`, `:sort active`, `:oven none`, `:clear`).

### Letting an agent do it

`.claude/skills/feast-meal/` is a Claude Code skill (and `.claude/agents/meal-builder.md` a
small-model agent that uses it) for requests like "make me sesame chicken on rice with
steamed bok choy": it searches the library, finds and imports a recipe for each missing dish,
tunes it, writes the meal, checks it and solves it, reporting sources and assumptions.

## Importing recipes, lineage and shopping lists

    uv run feast sync                                        # fetch every recipe recorded in library/overrides/
    uv run feast import https://example.com/some-recipe      # -> library/imported/dishes/<title>.yaml
    uv run feast import URL --html saved_page.html --name my_dish
    uv run feast lineage meals/friendsgiving.yaml            # where did each dish come from?
    uv run feast shopping meals/friendsgiving.yaml [--scale 1.5]

`feast import` reads the page's schema.org recipe data with
[recipe-scrapers](https://github.com/hhursev/recipe-scrapers) and writes a **draft** dish:
parsed ingredients (`quantity`/`unit`/`item`), servings, a `provenance:` block, and the
instructions turned into a sequential chain of steps (oven temperatures/times, burners and
step classes guessed from the wording; °C converted; a reheat step after the last heating
step). Parsing uses spaCy (instructions), ingredient-slicer (ingredient lines) and pint
(units); the spaCy model is a pinned dependency, nothing downloads at run time.

The draft is only a starting point; real pages are messy. The meal's own step structure and
numbers live in tracked `library/overrides/dishes/`, merged over the draft. Recipe text is
never committed: `library/imported/` is git-ignored (recipe text can be copyrighted) and each
user rebuilds it with `feast sync`. See `library/README.md` for the lineage model.

`feast shopping` sums ingredients across the meal's dishes (cups with tablespoons, pounds with
ounces) and lists each item with the dishes that use it; dishes without an ingredient list are
reported.
