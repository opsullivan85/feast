#!/usr/bin/env python
"""Stress-test the default objective weights over many generated meals.

    uv run python scripts/calibrate_weights.py                       # 24 random + named scenarios
    uv run python scripts/calibrate_weights.py -n 40 --time-limit 10
    uv run python scripts/calibrate_weights.py --sweep chef_balance,optional_step
    uv run python scripts/calibrate_weights.py --scale chef_balance=2 --scale temp_reversal=0.5

Scenarios are random (but seeded, so reproducible) combinations of library kitchens, chefs and
dishes, plus a few hand-picked ones. Each is solved with the weights under test and judged
against a rubric (see RUBRIC). Weights cannot make a problem infeasible, so scenarios that are
infeasible even with a long horizon are reported separately and excluded from the pass rates.
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from feast.metrics import Metrics, schedule_metrics
from feast.solver import Infeasible, solve
from feast.spec import ProblemError, parse_problem
from feast.spec.compose import available, compose, library_roots
from feast.spec.schema import Problem

ROOT = Path(__file__).resolve().parent.parent
ROOTS = library_roots(ROOT / "meals" / "x.yaml")

# --------------------------------------------------------------------------------------------
# The rubric: what "works out fairly well" means. (name, description, test on Metrics).
# --------------------------------------------------------------------------------------------
RUBRIC: list[tuple[str, str, Any]] = [
    ("valid", "independent verifier finds no violations", lambda m: m.valid),
    (
        "balanced",
        "busiest chef <= 1.35x an even share (2+ chefs)",
        lambda m: m.workload_skew is None or m.workload_skew <= 1.35,
    ),
    ("no_idle_chef", "nobody idle (>=25% of an even share)", lambda m: m.idle_chefs == 0),
    ("calm_oven", "oven dial reverses direction <= 3 times", lambda m: m.temp_reversals <= 3),
    (
        "few_dial_moves",
        "oven dial adjusted <= 6 separate times",
        lambda m: m.temp_changes <= 6,
    ),
    (
        "focused_chefs",
        "chefs change task type on <= 60% of consecutive tasks",
        lambda m: m.class_switch_rate <= 0.60,
    ),
    (
        "few_reheats",
        "uses <= 60% of the available reheats",
        lambda m: m.reheat_options == 0 or m.reheats <= 0.6 * m.reheat_options,
    ),
]


@dataclass
class Scenario:
    name: str
    kitchen: str
    chefs: list[str]
    dishes: list[str]
    horizon_h: int = 6
    serve: str = "19:00"

    def data(self, horizon_h: int | None = None) -> dict[str, Any]:
        h = horizon_h or self.horizon_h
        sh, sm = map(int, self.serve.split(":"))
        start = sh * 60 + sm - h * 60
        return {
            "name": self.name,
            "serve_at": self.serve,
            "earliest_start": f"{start // 60 % 24}:{start % 60:02d}",
            "kitchen": self.kitchen,
            "chefs": self.chefs,
            "dishes": self.dishes,
        }


NAMED = [
    Scenario(
        "friendsgiving",
        "home",
        ["owen", "selina"],
        [
            "baked_spiral_ham_glazed",
            "pumpkin_pie_classic",
            "roasted_carrots_potatoes_onions",
            "baked_mac_and_cheese_cheddar",
            "buttermilk_biscuits_flaky",
        ],
        5,
    ),
    Scenario(
        "big_thanksgiving",
        "big",
        ["owen", "selina", "alex", "maya"],
        [
            "turkey",
            "stuffing",
            "mashed_potatoes",
            "gravy",
            "green_bean_casserole",
            "sweet_potatoes",
            "cranberry_sauce",
            "dinner_rolls",
            "pumpkin_pie",
            "apple_pie",
            "brussels_sprouts",
        ],
        8,
    ),
    Scenario(
        "weeknight_pair",
        "apartment",
        ["owen", "selina"],
        ["roast_chicken", "brussels_sprouts", "garlic_bread", "salad"],
        4,
    ),
    Scenario("solo_studio", "studio", ["jordan"], ["roast_chicken", "salad", "cornbread"], 4),
    Scenario(
        "dinner_party",
        "home",
        ["owen", "selina", "priya"],
        ["lasagna", "garlic_bread", "salad", "apple_pie", "deviled_eggs"],
        5,
    ),
    Scenario(
        "catering",
        "commercial",
        ["alex", "maya", "priya", "sam"],
        [
            "turkey",
            "baked_spiral_ham_glazed",
            "stuffing",
            "mashed_potatoes",
            "dinner_rolls",
            "cornbread",
            "green_bean_casserole",
            "brussels_sprouts",
            "gravy",
            "pumpkin_pie",
        ],
        8,
    ),
]


def build(sc: Scenario, horizon_h: int | None = None, **overrides: Any) -> Problem | None:
    """Problem for a scenario (None if the library items are incompatible)."""
    data = sc.data(horizon_h)
    data.update(overrides)
    try:
        return parse_problem(compose(data, ROOTS))
    except ProblemError:
        return None


def feasible(sc: Scenario) -> bool:
    """Quick screen: can this meal be cooked at all? (weights never change the answer)"""
    p = build(sc, sc.horizon_h + 3, chef_planning="after")
    if p is None:
        return False
    try:
        solve(p, time_limit=4, assign=False)
    except Infeasible:
        return False
    return True


def random_scenarios(n: int, seed: int) -> list[Scenario]:
    """Seeded random meals, screened so that each one is cookable (some random draws ask a
    2-rack oven to finish two 2-rack roasts at once, or one cook to make nine dishes)."""
    rng = random.Random(seed)
    kitchens, chefs, dishes = (available(ROOTS, k) for k in ("kitchen", "chef", "dish"))
    out: list[Scenario] = []
    while len(out) < n:
        kitchen = rng.choice(kitchens)
        crew = rng.sample(chefs, rng.choice([1, 2, 2, 2, 3, 3, 4]))
        menu = rng.sample(dishes, rng.randint(min(3, len(dishes)), min(9, len(dishes))))
        sc = Scenario(f"rand{len(out):02d}", kitchen, crew, menu, rng.choice([5, 6, 7]))
        for dish in list(menu):  # drop dishes this kitchen cannot make (e.g. needs a broiler)
            if build(Scenario("t", kitchen, crew, [dish])) is None:
                menu.remove(dish)
        if len(menu) >= 3 and feasible(sc):
            out.append(sc)
    return out


@dataclass
class Result:
    name: str
    status: str  # ok | infeasible | error
    seconds: float
    summary: str
    metrics: Metrics | None = None
    passed: dict[str, bool] | None = None
    horizon_h: int = 0


def run_one(sc: Scenario, time_limit: float, scale: dict[str, float]) -> Result:
    last_err = ""
    for horizon in (sc.horizon_h, sc.horizon_h + 3):  # extend once if the first is too tight
        p = build(sc, horizon)
        if p is None:
            return Result(sc.name, "error", 0.0, "library items incompatible")
        if scale:
            w = p.weights
            p = p.model_copy(
                update={
                    "weights": w.model_copy(update={k: getattr(w, k) * f for k, f in scale.items()})
                }
            )
        t0 = time.time()
        try:
            s = solve(p, time_limit=time_limit)
        except Infeasible as e:
            last_err = str(e)
            continue
        m = schedule_metrics(p, s)
        passed = {name: bool(test(m)) for name, _, test in RUBRIC}
        summary = (
            f"{p.kitchen.oven.slots if p.kitchen.oven else 0}-rack/"
            f"{len(p.kitchen.burners)}-burner, {len(p.kitchen.chefs)} chefs, "
            f"{len(p.dishes)} dishes, {horizon}h"
        )
        return Result(sc.name, "ok", time.time() - t0, summary, m, passed, horizon)
    return Result(sc.name, "infeasible", 0.0, last_err[:60])


def report(results: list[Result], title: str) -> dict[str, Any]:
    ok = [r for r in results if r.status == "ok" and r.metrics]
    print(f"\n=== {title} ===")
    print(
        f"{'scenario':18} {'setup':44} {'sec':>5} {'skew':>5} {'rev':>3} {'rht':>5} "
        f"{'cls%':>5} {'dsh%':>5} fails"
    )
    for r in results:
        if r.status != "ok" or not r.metrics:
            print(f"{r.name:18} {r.status.upper():44} ({r.summary})")
            continue
        m = r.metrics
        fails = ",".join(k for k, v in (r.passed or {}).items() if not v) or "-"
        skew = f"{m.workload_skew:.2f}" if m.workload_skew is not None else "  - "
        print(
            f"{r.name:18} {r.summary:44} {r.seconds:5.1f} {skew:>5} {m.temp_reversals:3d} "
            f"{m.reheats:2d}/{m.reheat_options:<2d} {100 * m.class_switch_rate:5.0f} "
            f"{100 * m.dish_switch_rate:5.0f} {fails}"
        )
    summary: dict[str, Any] = {
        "scenarios": len(results),
        "solved": len(ok),
        "infeasible": sum(r.status == "infeasible" for r in results),
    }
    if not ok:
        return summary
    print("\nrubric pass rates (solved scenarios):")
    rates = {}
    for name, desc, _ in RUBRIC:
        k = sum(1 for r in ok if (r.passed or {}).get(name))
        rates[name] = k / len(ok)
        print(f"  {name:14} {k:3d}/{len(ok):<3d} {100 * rates[name]:5.0f}%  {desc}")
    skews = [r.metrics.workload_skew for r in ok if r.metrics and r.metrics.workload_skew]
    times = [r.seconds for r in ok]
    score = statistics.mean(rates.values())
    print(
        f"\nmedian solve {statistics.median(times):.1f}s (max {max(times):.1f}s); "
        f"median skew {statistics.median(skews) if skews else float('nan'):.2f}; "
        f"mean rubric score {100 * score:.0f}%  [infeasible: {summary['infeasible']}]"
    )
    summary.update(rates=rates, score=score)
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("-n", type=int, default=24, help="random scenarios (plus the named ones)")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--time-limit", type=float, default=8.0, help="seconds per solve")
    ap.add_argument("--no-named", action="store_true")
    ap.add_argument("--only", help="comma-separated scenario names to run")
    ap.add_argument(
        "--scale",
        action="append",
        default=[],
        metavar="WEIGHT=FACTOR",
        help="multiply a default weight (repeatable)",
    )
    ap.add_argument("--sweep", help="comma-separated weights to scale (see --factors)")
    ap.add_argument("--factors", default="0.5,2", help="scale factors for --sweep")
    ap.add_argument("--json", type=Path, help="write the summary here")
    args = ap.parse_args()

    named = [] if args.no_named else [sc for sc in NAMED if build(sc) is not None]
    if len(named) < (0 if args.no_named else len(NAMED)):
        print("(skipping named scenarios whose dishes are not in your library)")
    scenarios = named + random_scenarios(args.n, args.seed)
    if args.only:
        keep = set(args.only.split(","))
        scenarios = [s for s in scenarios if s.name in keep]
    scale = {k: float(v) for k, v in (a.split("=") for a in args.scale)}

    summaries: dict[str, Any] = {}
    runs: list[tuple[str, dict[str, float]]] = [
        ("defaults" if not scale else f"scale {scale}", scale)
    ]
    if args.sweep:
        runs = [("defaults", {})] + [
            (f"{w} x{f}", {w: f})
            for w in args.sweep.split(",")
            for f in (float(x) for x in args.factors.split(","))
        ]
    for title, sc in runs:
        results = [run_one(s, args.time_limit, sc) for s in scenarios]
        summaries[title] = report(results, title)
        sys.stdout.flush()
    if args.sweep:
        print("\n=== sweep summary (mean rubric score) ===")
        for title, s in summaries.items():
            if "score" in s:
                print(
                    f"  {title:28} {100 * s['score']:5.1f}%  "
                    + " ".join(f"{k[:6]}={100 * v:3.0f}" for k, v in s["rates"].items())
                )
    if args.json:
        args.json.write_text(json.dumps(summaries, indent=2, default=asdict))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
