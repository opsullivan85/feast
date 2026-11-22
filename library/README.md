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
    dishes: [baked_spiral_ham_glazed, pumpkin_pie_classic, roasted_carrots_potatoes_onions]

Tweak a library item in place with `from:`, or override a dish by name:

    kitchen: {from: home, oven: {slots: 2}}
    chefs:   [owen, {from: selina, preferences: {baking: 3}}]
    dishes:  [baked_spiral_ham_glazed, {pumpkin_pie_classic: {hot_hold: 0}}]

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

## Tags: finding dishes

Every dish can carry a `tags:` block (all optional; `feast import` pre-fills a guess from the
page's category/cuisine/keywords, the title and the ingredients; fix it with `feast tag`):

    tags:
      course: main                    # starter main side soup salad bread dessert drink sauce breakfast snack staple
      role: [protein]                 # protein carb vegetable fruit sauce dairy treat
      cuisine: [chinese]              # open list; groups work in search: asian, south-asian,
                                      # european, mediterranean, middle-eastern, latin-american, north-american
      kind: stir-fry                  # open list: soup stew curry pasta noodles rice-dish salad casserole
                                      # roast stir-fry grill bake bread sandwich pie cake cookie pudding dip ...
      main: [chicken, broccoli]       # primary ingredients
      diet: [gluten-free]             # vegetarian vegan pescatarian gluten-free dairy-free nut-free
      vibes: [savory, crispy]         # light hearty comforting fresh rich savory sweet spicy tangy smoky
                                      # creamy crispy festive fancy quick make-ahead crowd-pleaser
                                      # kid-friendly warm cold

`course: staple` is for plain building blocks cooked simply and served with other dishes: the
rice varieties, other grains and lentils, plain pasta and noodles, baked or boiled potatoes,
simply steamed or roasted vegetables, boiled eggs, warm tortillas. (`feast search course:staple
role:carb main:rice`; `main:` matches a word of a hyphenated ingredient, so `main:rice` finds
brown-rice and rice-vermicelli too.)

Closed lists (`course`, `role`, `diet`, `vibes`) reject typos; `feast tags` prints them with
counts. Imported dishes keep their tags in the tracked file (`library/overrides/dishes/`), in a
block `feast tag` manages:

    feast tag sesame_chicken                         # show
    feast tag sesame_chicken course=main vibes=savory,crispy
    feast tag sesame_chicken vibes=light --add       # add to a list;  --remove removes

Search with words and facets (`-` excludes):

    feast search chicken -rice
    feast search cuisine:asian role:protein vibe:light
    feast search course:side -diet:vegetarian uses:stove effort:low

Derived facets need no tagging: `uses:` oven / stove / no-cook; `effort:` low / medium / high
(hands-on <= 20 / <= 45 / more minutes); `time:` quick / moderate / long (start to finish
<= 45 / <= 120 / more). The same filters work in the TUI's filter box.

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

A tracked dish in `dishes/` wins over an imported one of the same name.

## Hand-written dishes and the rice cooker

Dishes that don't come from a web page live in `library/dishes/` (tracked), with a `provenance:`
block naming their source. The 21 `*_rice_cooker` dishes are written from the Zojirushi
NS-TSC10/18 manual: the White/Sushi, Quick, Brown, Porridge, Mixed, Sweet, Steam and Cake menus
with the manual's times (the two models' ranges are merged), the steaming times per food, and
its sushi, mixed-rice, sweet-rice, tuna-bowl and cake recipes. The home kitchen declares the
cooker as a pool (`pools: {rice_cooker: 1}`), so the solver runs only one cooker dish at a time
and the resource page shows a "Rice Cooker" lane. A cooking step looks like:

    cook: {duration: [45, 60], chef: none, heat: true, uses: {rice_cooker: 1}}

`chef: none` (nobody has to watch it), `heat: true` (it heats the dish even though it uses no oven
or burner), and rice dishes carry `hot_hold: 720` because the cooker keeps rice warm for up to 12
hours. Other kitchens have no `rice_cooker`, so those dishes are rejected there with a message
naming the pools the kitchen does have. Find them with `feast search uses:rice-cooker`.
