# feast

Declarative kitchen scheduler. Describe a **kitchen** (chefs, oven, burners, other limited
equipment) and **dishes** (DAGs of steps with duration/temperature *ranges*) in YAML; `feast`
finds a schedule with [OR-Tools CP-SAT](https://developers.google.com/optimization) so that
everything is ready at serving time.

    uv sync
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
dishes: [ham, pie, veggies, mac_and_cheese, biscuits]
# optional: tick_minutes, chef_planning, weights: {...}
```

    uv run feast library                       # what is available (kitchens, chefs, dishes)
    kitchen: {from: home, oven: {slots: 2}}    # tweak a library kitchen / chef in place
    dishes:  [ham, {pie: {hot_hold: 0}}]       # override a library dish by name

Everything can also be written inline (no library needed). A dish in the library:

```yaml
# library/dishes/veggies.yaml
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

Oven model: one dial value per tick, ramp-limited from ambient (so preheating emerges from the
constraints). A step running in the oven needs the dial inside its window for its whole
duration. Soft costs (see `weights`): total dial movement, direction reversals, optional steps,
time between last heating and serving, overall span.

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
