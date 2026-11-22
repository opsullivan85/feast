"""Finding the earliest feasible serve time ("start at 6 and cook until it is done").

Feasibility is monotone in the horizon: any schedule that works for a serve time still works
for a later one (shift everything later, within the same start), so a binary search over the
number of ticks finds the earliest. Each probe is a quick timing-only solve."""

from __future__ import annotations

import math

from feast.spec.schema import Problem, Step

PROBE_SECONDS = 6.0


def _chain_ticks(steps: dict[str, Step], tick: int) -> int:
    done: dict[str, int] = {}

    def finish(name: str) -> int:
        if name not in done:
            step = steps[name]
            own = max(1, math.ceil(step.duration[0] / tick))
            done[name] = own + max(
                (finish(e.step) for e in step.after if e.step in steps), default=0
            )
        return done[name]

    return max((finish(n) for n in steps), default=0)


def critical_path_ticks(problem: Problem) -> int:
    """Lower bound on the horizon: the longest chain of required steps at minimum durations."""
    return max(
        [1]
        + [
            _chain_ticks({n: s for n, s in d.steps.items() if not s.optional}, problem.tick_minutes)
            for d in problem.dishes.values()
        ]
    )


def earliest_serve(problem: Problem, *, workers: int = 8, seed: int = 0) -> Problem:
    """The same problem with ``serve_at`` set to the earliest time everything can be ready."""
    from feast.solver.solve import Infeasible, _solve_fixed

    tick, start = problem.tick_minutes, problem.earliest_start
    hi = (problem.serve_at - start) // tick

    def at(n: int) -> Problem:
        return problem.model_copy(
            update={"serve_at": start + n * tick, "asap": False, "chef_planning": "after"}
        )

    def feasible(n: int) -> bool:
        try:
            _solve_fixed(at(n), time_limit=PROBE_SECONDS, workers=workers, seed=seed, assign=False)
        except Infeasible:
            return False
        return True

    if not feasible(hi):
        hours = (hi * tick) // 60
        raise Infeasible(
            f"no schedule finishes within {hours} hours of the start: check the dishes and kitchen"
        )
    lo = min(critical_path_ticks(problem), hi)
    while lo < hi:  # smallest feasible horizon in [lo, hi]
        mid = (lo + hi) // 2
        if feasible(mid):
            hi = mid
        else:
            lo = mid + 1
    return problem.model_copy(update={"serve_at": start + hi * tick, "asap": False})
