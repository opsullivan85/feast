# Library

Reusable pieces that meal files (`../meals/*.yaml`) compose by name:

    kitchens/<name>.yaml   oven, burners, pools           (no chefs)
    chefs/<name>.yaml      name + preferences by step class
    dishes/<name>.yaml     steps (a DAG) and hot_hold

A meal file is just:

    serve_at: "19:00"
    earliest_start: "14:00"
    kitchen: home
    chefs: [owen, selina]
    dishes: [ham, pie, veggies]

Tweak a library item in place with `from:`, or override a dish by name:

    kitchen: {from: home, oven: {slots: 2}}
    chefs:   [owen, {from: selina, preferences: {baking: 3}}]
    dishes:  [ham, {pie: {hot_hold: 0}}]

## Step classes

`class` is the kind of work a step is; chef preferences and context-switch costs key on it.
Stick to this vocabulary so chefs' preferences apply across dishes:

| class       | meaning                                         |
|-------------|-------------------------------------------------|
| `chopping`  | knife work: chop, slice, grate, carve           |
| `gathering` | collecting / measuring / seasoning / glazing    |
| `baking`    | assembling pastry or dough, tending the oven    |
| `stove`     | anything on a burner                            |
| `mixing`    | stirring, whisking, mashing (bench work)        |
| `serving`   | plating, garnishing                             |

## Imported recipes and lineage

No recipe text is tracked in git. Dishes come from public recipes via `feast import`:

    library/overrides/dishes/<name>.yaml  tracked: the dish as we use it
                                          = `provenance:` block + our tuning (steps, numbers)
    library/imported/dishes/<name>.yaml   git-ignored: the scraped draft (verbatim text,
                                          ingredients), also carrying the provenance

* **Lineage lives in the dish file.** The top of each tracked dish file holds a `provenance:`
  block written by the importer: source URL, site, author, original title, UTC retrieval
  time, a hash of the scraped recipe (`source_sha256`), a hash of the generated draft
  (`generated_sha256`) and the importer/scraper versions. The rest of the file (our tuning,
  comments) is never touched when the block is refreshed.
* **Rebuild on a new machine:** `uv run feast sync` re-fetches every dish whose tracked file
  records a URL and that you lack. `--refresh` re-fetches all, updates the lineage block and
  reports `SOURCE CHANGED` if a page was edited since; it skips (without `--force`) any
  imported draft that was hand-edited.
* **Overrides** merge over the draft like a meal-file override, plus: `key: null` deletes a
  key (e.g. a step), and `steps: {$replace: true, ...}` discards the imported steps and uses
  the ones given. Imported ingredients are kept.
* **`uv run feast lineage meals/friendsgiving.yaml`** prints, per dish, the source URL, when
  and with what it was imported, which keys the tuning touches, and warnings: the draft was
  edited by hand, or the tuning was made against an older draft than the current import.

A tracked dish in `dishes/` (none right now) wins over an imported one of the same name.
