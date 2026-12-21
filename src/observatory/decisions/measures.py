"""Measure each finalist of a run against the workload's acceptance criteria.

Every requirement gets one of three states:
- meets: the whole interval is inside the limit
- fails: the whole interval is outside it (or a critical failure was seen)
- uncertain: the interval crosses the limit; `needed` says how many cases would settle
  it if the observed rates held
Nothing here decides the disposition: that is decisions.disposition.
"""

import hashlib
import math
from dataclasses import dataclass, field, replace
from typing import Literal

from observatory.contracts import Acceptance, Case, Project, Route, Trial
from observatory.decisions.paired import Paired, compare
from observatory.decisions.stats import (
    cases_needed_loss,
    cases_needed_quality,
    cases_needed_zero,
    grouped_bootstrap,
    paired_interval,
    upper_bound,
    wilson,
)
from observatory.report.terminal import RunView, load_view, paired_for
from observatory.runner.store import Store

State = Literal["meets", "fails", "uncertain"]
MAX_ERROR_SHARE = 0.10  # more infrastructure errors than this: too few results to judge


@dataclass(frozen=True)
class Requirement:
    name: Literal["quality", "loss", "critical", "latency", "goal"]
    state: State
    value: float | None
    limit: float | None
    interval: tuple[float, float] | None
    detail: str
    needed: int | None = None  # cases that would settle it, if the rates held
    lean: Literal["meets", "fails"] | None = None  # uncertain only: where the value sits


@dataclass
class DeploymentMeasures:
    deployment_id: str
    cases: int
    graded: int  # cases with an answer to grade
    passed: int
    errors: int  # infrastructure errors among the latest attempts
    unstable: list[str]  # cases that passed on some repeats only
    cost_usd: float | None  # every attempt, retries and failures included; None: unpriced
    cost_per_success: float | None
    p95_ms: float | None
    latency_calls: int
    paired: Paired | None = None
    requirements: list[Requirement] = field(default_factory=list)
    route: Route | None = None  # set for a hybrid rule

    @property
    def error_share(self) -> float:
        return self.errors / self.cases if self.cases else 0.0

    def requirement(self, name: str) -> Requirement:
        return next(r for r in self.requirements if r.name == name)


@dataclass
class RunMeasures:
    run_id: str
    workload_id: str
    acceptance: Acceptance
    current: DeploymentMeasures
    finalists: dict[str, DeploymentMeasures]
    hybrids: dict[str, DeploymentMeasures] = field(default_factory=dict)
    skipped_routes: dict[str, str] = field(default_factory=dict)  # rule name → why


def p95(values: list[float]) -> float | None:
    """Nearest-rank 95th percentile."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]


def _state(interval: tuple[float, float], at_least: float) -> State:
    lo, hi = interval
    return "meets" if lo >= at_least else "fails" if hi < at_least else "uncertain"


def _base(view: RunView, attempts: list[Trial], name: str,
          side: dict[str, str]) -> DeploymentMeasures:
    """Measures for `name`, taking each case from the deployment `side` names for it: one
    deployment for a finalist, a mix for a hybrid rule."""
    results = {cid: view.results[dep][cid] for cid, dep in side.items()
               if cid in view.results[dep]}
    graded = [r for r in results.values() if r.grade.outcome != "error"]
    passed = sum(r.grade.outcome == "pass" for r in graded)
    mine = [t for t in attempts if t.status != "sent" and side.get(t.case_id) == t.deployment_id]
    amounts = [t.cost_usd if t.cost_usd is not None else t.charged_usd for t in mine]
    cost = None if any(a is None for a in amounts) else sum(a for a in amounts if a)
    times = [t.total_ms for dep in set(side.values()) for t in view.trials[dep]
             if side.get(t.case_id) == dep and t.status == "ok" and t.total_ms]
    return DeploymentMeasures(
        deployment_id=name, cases=len(results), graded=len(graded), passed=passed,
        errors=sum(r.grade.outcome == "error" for r in results.values()),
        unstable=[cid for cid, r in results.items() if r.unstable], cost_usd=cost,
        cost_per_success=cost / passed if cost is not None and passed else None,
        p95_ms=p95(times), latency_calls=len(times))


def routes_to(route: Route, case: Case) -> bool:
    """Whether a rule sends this case to its candidate: every named input must match."""
    return all(case.input.get(k) in values for k, values in route.when.items())


def _seed(*parts: str) -> int:
    return int(hashlib.sha256("|".join(parts).encode()).hexdigest()[:8], 16)


def _requirements(view: RunView, a: Acceptance, m: DeploymentMeasures,
                  cur: DeploymentMeasures) -> list[Requirement]:
    p = m.paired
    assert p is not None
    out = []
    n, k, conf = m.graded, m.passed, a.confidence

    q = wilson(k, n, conf)
    out.append(Requirement(
        "quality", _state(q, a.min_quality), k / n if n else None, a.min_quality, q,
        f"{k}/{n} passed", cases_needed_quality(k / n, a.min_quality, conf) if n else None))

    comparable = [c for c in p.cases if c.change != "incomplete"]
    if comparable:
        newcombe = paired_interval(both_pass=p.both_pass, broken=p.broken, fixed=p.fixed,
                                   both_fail=p.both_fail, conf=conf)
        by_group: dict[str, list[int]] = {}
        for c in comparable:
            step = {"fixed": 1, "broken": -1}.get(c.change, 0)
            by_group.setdefault(view.cases[c.case_id].group, []).append(step)
        boot = grouped_bootstrap(by_group, seed=_seed(view.workload_id, m.deployment_id,
                                                      *sorted(by_group)),
                                 conf=conf)  # same evidence, same interval
        interval = (min(newcombe[0], boot[0]), max(newcombe[1], boot[1]))
        est = p.net / len(comparable)
        out.append(Requirement(
            "loss", _state(interval, -a.max_loss), est, -a.max_loss, interval,
            f"fixed {p.fixed}, broken {p.broken} of {len(comparable)} comparable cases "
            f"in {len(by_group)} groups",
            cases_needed_loss(both_pass=p.both_pass, broken=p.broken, fixed=p.fixed,
                              both_fail=p.both_fail, groups=by_group, max_loss=a.max_loss,
                              conf=conf)))
    else:
        out.append(Requirement("loss", "uncertain", None, -a.max_loss, None,
                               "no comparable cases"))

    crit = len(p.critical_failures)
    bound = upper_bound(crit, n, conf)
    out.append(Requirement(
        "critical", "fails" if crit else ("meets" if bound <= a.max_critical_rate
                                          else "uncertain"),
        crit, a.max_critical_rate, (0.0, bound),
        ", ".join(p.critical_failures) if crit else
        f"none in {n} cases; the rate could still be up to {bound:.0%}",
        None if crit else cases_needed_zero(a.max_critical_rate, conf)))

    if a.max_p95_ms is not None:
        v = m.p95_ms
        out.append(Requirement(
            "latency", "uncertain" if v is None else "meets" if v <= a.max_p95_ms else "fails",
            v, a.max_p95_ms, None, f"p95 of {m.latency_calls} calls, one at a time"))

    out.append(_goal(a, m, cur, out))
    return [_lean(r) for r in out]


def _lean(r: Requirement) -> Requirement:
    """For an uncertain requirement, which side of the limit the observed value is on."""
    if r.state != "uncertain" or r.value is None or r.limit is None:
        return r
    if r.name == "critical":
        return replace(r, lean="meets" if r.value == 0 else "fails")
    return replace(r, lean="meets" if r.value >= r.limit else "fails")


def _goal(a: Acceptance, m: DeploymentMeasures, cur: DeploymentMeasures,
          reqs: list[Requirement]) -> Requirement:
    want = a.min_improvement
    if a.goal == "quality":
        loss = next(r for r in reqs if r.name == "loss")
        if loss.interval is None:
            return Requirement("goal", "uncertain", None, want, None, "no comparable cases")
        return Requirement("goal", _state(loss.interval, want), loss.value, want, loss.interval,
                           f"quality gain of at least {want:.0%} points")
    mine, theirs, what = ((m.cost_per_success, cur.cost_per_success, "cost per successful task")
                          if a.goal == "cost" else (m.p95_ms, cur.p95_ms, "p95 latency"))
    if not mine or not theirs:
        return Requirement("goal", "uncertain", None, want, None,
                           f"{what} unknown: unpriced or no successful calls")
    gain = 1 - mine / theirs
    return Requirement("goal", "meets" if gain >= want else "fails", gain, want, None,
                       f"{what} {gain:.0%} lower than the current model's")


def measure(project: Project, run_id: str) -> RunMeasures:
    view = load_view(project, run_id)
    w = project.workload(view.workload_id)
    if w.acceptance is None:
        raise ValueError(f"workload {w.id} has no acceptance criteria")
    store = Store(project.root / "runs" / "observatory.db")
    try:
        attempts = store.trials(run_id)
    finally:
        store.close()
    inc = project.incumbent.id
    if inc not in view.results:
        raise ValueError(f"the current model ({inc}) is not in run {run_id}")
    every = list(view.run_case_ids)
    current = _base(view, attempts, inc, dict.fromkeys(every, inc))
    finalists = {}
    for dep in view.results:
        if dep == inc:
            continue
        m = _base(view, attempts, dep, dict.fromkeys(every, dep))
        m.paired = paired_for(view, dep)
        m.requirements = _requirements(view, w.acceptance, m, current)
        finalists[dep] = m
    hybrids, skipped = {}, {}
    for r in w.hybrid:
        if r.send_to not in view.results:
            skipped[r.name] = f"{r.send_to} is not in run {run_id}"
            continue
        side = {cid: r.send_to if routes_to(r, view.cases[cid]) else inc for cid in every}
        h = _base(view, attempts, f"hybrid:{r.name}", side)
        grades = [replace(view.results[dep][cid].grade, deployment_id=h.deployment_id)
                  for cid, dep in side.items() if cid in view.results[dep]]
        h.paired = compare(view.grades[inc], grades,
                           critical_cases={c.id for c in view.cases.values() if c.critical},
                           critical_errors=set(w.critical_errors))
        h.route = r
        h.requirements = _requirements(view, w.acceptance, h, current)
        hybrids[r.name] = h
    return RunMeasures(run_id, w.id, w.acceptance, current, finalists, hybrids, skipped)
