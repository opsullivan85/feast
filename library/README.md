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

## Imported recipes

The tracked `dishes/` hold only the original friendsgiving meal. Recipes you pull in with
`feast import` go to `library/imported/dishes/`, which is git-ignored (recipe text can be
copyrighted, so each user builds their own library). They are found by name exactly like
tracked dishes; a tracked dish wins if names collide.
