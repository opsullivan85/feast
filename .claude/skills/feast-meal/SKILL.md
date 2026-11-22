---
name: feast-meal
description: Build a cooking schedule for a meal from a request like "make me sesame chicken on rice with steamed bok choy". Finds or imports a recipe for each dish into the feast library, tunes it, writes the meal file, checks it and solves it.
---

# Make a meal with feast

Run every command from the repo root with `uv run feast ...`. Work one dish at a time and
check each step's output before going on. Do not edit anything under `library/imported/`
(it is git-ignored scratch output) and never commit recipe text.

## 1. Name the dishes

Split the request into dishes: "sesame chicken on rice with steamed bok choy" is
`baked_sesame_chicken`, `white_rice_rice_cooker`, `steamed_garlic_bok_choy`.

**Dish names must be descriptive and unique: the library will hold hundreds of dishes.**
Lowercase, underscores, at least two words and ideally three or four, built from
*method + flavor/style + main ingredient + dish type*: `baked_spiral_ham_glazed`,
`pumpkin_pie_classic`, `pan_seared_chicken_thighs_lemon_herb`, `beef_broccoli_stir_fry`,
`spaghetti_carbonara_creamy`. Never a bare word like `ham`, `pie`, `rice` or `salad`; if a
variant already exists, say what differs (`fried_rice_egg_scallion` vs `fried_rice_pineapple_shrimp`).
`feast import` rejects one-word names and names already in the library: pick a more specific
name rather than forcing it. Always run `feast search` for the main ingredient first.
Defaults for kitchen, cooks and times come from `feast.yaml` (usually: start 6pm, finish as
soon as possible); keep them unless the user said otherwise. A fixed dinner time ("ready by
7") means `--serve-at 19:00`; "start at 5" means `--start 5pm`; times can be written 18:00,
6pm, now, +3h (after the start) or asap. Pass `--kitchen`, `--chefs`, `--serve-at`, `--start`
to `feast meal new` in step 5 (they are written into the meal file), or to `feast solve` /
`feast check` to try other settings without editing the file.

## 2. Reuse what exists

    uv run feast search sesame chicken        # words must all match; -word excludes
    uv run feast search cuisine:asian role:protein vibe:light     # facets, see `feast tags`
    uv run feast search --no-oven --max-active 20

If a result fits, use its name and skip to the next dish. `uv run feast show NAME` prints it.

**Rice and steamed food: use the rice cooker.** The home kitchen has a Zojirushi rice cooker
(a `rice_cooker` pool: one pot, one thing at a time). Plain rice, brown rice, sushi rice,
porridge, quick rice and steamed vegetables, fish, chicken and dumplings already exist as
`*_rice_cooker` dishes (`uv run feast search uses:rice-cooker`). Use those; do not import
stovetop rice or steaming recipes. Only flavored rices (coconut, cilantro-lime) are stovetop
dishes. These were written by hand from the manual and live in `library/dishes/`. If a request
needs a new cooker dish, write it in `library/dishes/` the same way: `uses: {rice_cooker: 1}`,
`chef: none`, `heat: true` on the cooking step, a short active prep step before and a stir or
serve step after it, and `hot_hold: 720` for rice (it keeps warm for up to 12 hours).

## 3. Import a recipe for each missing dish

1. WebSearch for `<dish> recipe`. Pick a page from a real recipe site (not a video, a
   roundup list, or a paywalled page) with an ingredient list, explicit times and
   temperatures.
2. `uv run feast import URL --name baked_sesame_chicken`
   - Exit 0: continue. Exit 1 ("no recipe found" etc.): try a different URL, up to 3 times,
     then tell the user which dish failed.
3. `uv run feast show baked_sesame_chicken` and read the steps.

## 4. Always tune the draft

The importer only guesses a chain of steps from the text: expect 10 to 20 steps with
fragments for names (`add`, `general`, `turn`) and inflated hands-on time. Treat the draft
as a skeleton and always rewrite it:

    uv run feast tune baked_sesame_chicken          # copies the draft steps into the tracked override
    # now edit library/overrides/dishes/baked_sesame_chicken.yaml (keep the lineage block on top)

Rewrite the `steps:` block (keep `$replace: true`) using only these fields:

| field | meaning |
|---|---|
| `duration: [lo, hi]` | minutes, whole numbers, at least 5 for anything that matters |
| `class` | `chopping` knife work; `gathering` measuring/seasoning/marinating setup; `baking` oven or dough; `stove` pan on a burner; `mixing` whisk/stir/mash; `serving` plate/garnish |
| `chef` | `active` (default: someone is busy the whole time); `start_end` (only needed at the start and end: oven, simmer, steam); `none` (nobody: rest, cool, marinate) |
| `oven: {temp: [lo, hi]}` | window of about +-25F around the recipe temperature; add `slots: 2` for a big roast |
| `burner` | `small`, `medium` or `large` (pot of water/rice = large) |
| `after: [step, ...]` | steps that must finish first; leave it out for steps that can start immediately |
| `after: [{step: x, max_lag: 10}]` | must start within 10 minutes of x ending (keeps food hot) |
| `optional: true` | reheat steps only: needs `after`, and an oven or burner |
| `text` | one short paraphrase of what to do (your own words, not copied) |

Rules of thumb:
- Independent prep (chop, make sauce, marinate) has no `after`, and the cooking step lists all of it.
- One step per real action; merge tiny steps. 3 to 8 steps per dish is typical.
- Hot dishes get `hot_hold: 30` at the top level and, when the dish uses the oven or a
  burner, an `optional: true` `reheat` step (10 to 15 minutes, oven `[300, 375]` or a small burner).
  Cold dishes (salad) get neither.
- Rice, noodles and steamed vegetables use a burner (`stove`, `chef: start_end`).

Then `uv run feast show baked_sesame_chicken` again: hands-on time should be roughly what the recipe
says (steamed rice about 15 min, a stir-fry 20 to 30), and every step should be a real action.

## 4b. Tag the dish

Imports pre-fill a guess. Check it and fix it so the dish can be found later:

    uv run feast tag baked_sesame_chicken            # show
    uv run feast tag baked_sesame_chicken course=main role=protein cuisine=chinese kind=stir-fry \
        main=chicken diet= vibes=savory,crispy

Values must come from the vocabulary (`uv run feast tags` lists it; unknown values are
rejected with the allowed list). `course`: starter main side soup salad bread dessert drink
sauce breakfast snack staple (`staple` = a plain building block like rice, a grain, plain
pasta, baked potatoes or simply steamed vegetables). `role`: protein carb vegetable fruit sauce dairy treat. `diet`:
vegetarian vegan pescatarian gluten-free dairy-free nut-free (only if every ingredient
qualifies). `vibes`: 1 to 4 of light hearty comforting fresh rich savory sweet spicy tangy
smoky creamy crispy festive fancy quick make-ahead crowd-pleaser kid-friendly warm cold.
`cuisine`, `kind` and `main` are free (lowercase): e.g. `main=chicken,broccoli`.

## 4c. Lint every dish you made

    uv run feast lint baked_sesame_chicken steamed_garlic_bok_choy

It checks the name, tags, ingredient list, step count (2 to 10), fragment step names, sane
hands-on time, provenance, and that the dish can be scheduled alone. Fix every problem it
lists (usually `feast tag` or the override file) and re-run until each dish says `ok`.

## 5. Write and check the meal

    uv run feast meal new sesame_chicken_dinner baked_sesame_chicken white_rice_rice_cooker steamed_garlic_bok_choy
    uv run feast check meals/sesame_chicken_dinner.yaml

`OK` means a schedule exists. `INVALID` names the problem (unknown dish, bad temperature
range, unreachable oven transition): fix the dish's override and re-run. `INFEASIBLE` means
the dishes cannot all be ready in time: ask the user for an earlier `--start`, or drop to
fewer dishes.

## 6. Solve and report

    uv run feast solve meals/sesame_chicken_dinner.yaml --out out/sesame_chicken_dinner
    uv run feast shopping meals/sesame_chicken_dinner.yaml
    uv run feast lineage meals/sesame_chicken_dinner.yaml

Tell the user: the dishes and their source URLs, which dishes you hand-tuned and why, the
shopping list, where the PDF/PNGs are (`out/<name>/schedule.pdf`), and any assumption you made
(serve time, kitchen, cooks). Do not invent ingredient quantities for dishes without an
ingredient list; say they have none.
