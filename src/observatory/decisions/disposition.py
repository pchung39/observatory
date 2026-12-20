"""Turn measured requirements into one of four dispositions, by fixed rules (SPEC §7).

First rule wins:
1. Insufficient evidence: the holdout is spent, or the current model has too many errors
   to compare with.
2. Pilot open weights: a finalist meets every requirement, including the goal.
3. Pilot a hybrid: a routing rule meets every requirement.
4. Insufficient evidence: nothing fails outright, but something is uncertain or could not
   be judged (too many errors, unstable repeats).
5. Keep the current model: every option fails a requirement.
"""

from dataclasses import dataclass, field
from typing import Literal

from observatory.decisions.measures import MAX_ERROR_SHARE, DeploymentMeasures, RunMeasures

Disposition = Literal["pilot_open_weights", "pilot_hybrid", "keep_current",
                      "insufficient_evidence"]
LABEL = {"pilot_open_weights": "Pilot open weights", "pilot_hybrid": "Pilot a hybrid",
         "keep_current": "Keep the current model",
         "insufficient_evidence": "Insufficient evidence"}
REQUIREMENT = {"quality": "quality", "loss": "loss against the current model",
               "critical": "critical failures", "latency": "p95 latency", "goal": "the goal"}


@dataclass(frozen=True)
class Option:
    name: str
    measures: DeploymentMeasures
    hybrid: bool
    fails: list[str]  # why it fails, one line per requirement
    open: list[str]  # why it cannot be judged yet

    @property
    def state(self) -> Literal["meets", "fails", "uncertain"]:
        return "fails" if self.fails else "uncertain" if self.open else "meets"


@dataclass
class Recommendation:
    disposition: Disposition
    headline: str
    best: str | None
    runner_up: str | None
    reasons: list[str] = field(default_factory=list)
    rejections: dict[str, list[str]] = field(default_factory=dict)
    would_change: list[str] = field(default_factory=list)
    options: list[Option] = field(default_factory=list)

    @property
    def label(self) -> str:
        return LABEL[self.disposition]


def _option(name: str, m: DeploymentMeasures, hybrid: bool) -> Option:
    fails, open_ = [], []
    for r in m.requirements:
        line = f"{REQUIREMENT[r.name]}: {r.detail}"
        if r.state == "fails":
            fails.append(line)
        elif r.state == "uncertain":
            open_.append(line + (f" (about {r.needed} cases would settle it)"
                                 if r.needed else ""))
    if m.error_share > MAX_ERROR_SHARE:
        open_.insert(0, f"{m.errors} of {m.cases} cases ended in infrastructure errors: "
                        "too few results to judge")
    if m.unstable:
        open_.insert(0, f"unstable on repeats: {', '.join(m.unstable)}")
    return Option(name, m, hybrid, fails, open_)


def _goal(o: Option) -> float:
    g = next((r for r in o.measures.requirements if r.name == "goal"), None)
    return g.value if g is not None and g.value is not None else float("-inf")


def _rank(options: list[Option]) -> list[Option]:
    order = {"meets": 0, "uncertain": 1, "fails": 2}
    return sorted(options, key=lambda o: (order[o.state], len(o.fails), len(o.open),
                                          -_goal(o), o.name))


def decide(m: RunMeasures, *, names: dict[str, str],
           holdout_spent: list[str] | None = None) -> Recommendation:
    def name(o: Option | None) -> str:
        if o is None:
            return "none"
        return f"the hybrid rule {o.name.split(':', 1)[1]}" if o.hybrid else names.get(
            o.name, o.name)

    options = [_option(d, x, False) for d, x in m.finalists.items()]
    options += [_option(x.deployment_id, x, True) for x in m.hybrids.values()]
    ranked = _rank(options)
    best = ranked[0] if ranked else None
    runner = ranked[1] if len(ranked) > 1 else None
    current = names.get(m.current.deployment_id, m.current.deployment_id)
    rec = Recommendation("insufficient_evidence", "", best.name if best else None,
                         runner.name if runner else None, options=ranked)
    rec.rejections = {o.name: o.fails for o in ranked if o.fails}
    goal = m.acceptance.goal

    if holdout_spent:
        rec.headline = (f"Not enough evidence: the holdout may have shaped what is being "
                        f"tested, so it cannot verify {name(best)}.")
        rec.reasons = [f"holdout spent: {s}" for s in holdout_spent]
        rec.would_change = ["Collect a fresh holdout of confirmed cases and verify again."]
        return rec
    if m.current.error_share > MAX_ERROR_SHARE:
        rec.headline = f"Not enough evidence: {current} had too many errors to compare with."
        rec.reasons = [f"{current}: {m.current.errors} of {m.current.cases} cases ended in "
                       "infrastructure errors"]
        rec.would_change = ["Rerun once the current model's provider is stable."]
        return rec

    for disposition, hybrid in (("pilot_open_weights", False), ("pilot_hybrid", True)):
        winners = [o for o in ranked if o.hybrid == hybrid and o.state == "meets"]
        if winners:
            w = winners[0]
            rec.disposition, rec.best = disposition, w.name  # type: ignore[assignment]
            others = [o for o in ranked if o is not w]
            rec.runner_up = others[0].name if others else None
            gain = _goal(w)
            what = {"cost": "cost per successful task", "latency": "p95 latency",
                    "quality": "errors"}[goal]
            rec.headline = (f"Pilot {name(w)}: it meets every requirement and cuts {what} "
                            f"by {gain:.0%}." if goal != "quality" else
                            f"Pilot {name(w)}: it meets every requirement and improves "
                            f"quality by {gain:+.0%} points.")
            rec.reasons = [f"{name(w)} meets quality, loss, critical-failure"
                           + (", latency" if m.acceptance.max_p95_ms else "")
                           + " and goal requirements on the holdout"]
            rec.would_change = [
                "A critical failure in the pilot, or pilot quality below "
                f"{m.acceptance.min_quality:.0%}, would end it."]
            return rec

    undecided = [o for o in ranked if o.state == "uncertain"]
    if undecided:
        u = undecided[0]
        rec.best = u.name
        rec.headline = (f"Not enough evidence to choose: {name(u)} fails nothing, but "
                        f"{len(u.open)} requirement{'s are' if len(u.open) != 1 else ' is'} "
                        "not settled.")
        rec.reasons = [f"{name(u)}: {x}" for x in u.open]
        needed = max((r.needed for r in u.measures.requirements
                      if r.state == "uncertain" and r.needed), default=None)
        if needed:
            rec.would_change.append(
                f"About {needed} confirmed holdout cases (now {u.measures.graded}) would "
                f"settle it, if {name(u)}'s results held.")
        rec.would_change += [f"{name(u)}: {x}" for x in u.open if "cases would" not in x]
        return rec

    rec.disposition = "keep_current"
    rec.headline = f"Keep {current}: every tested replacement fails a requirement."
    tested = len(ranked)
    rec.reasons = [f"{tested} option{'s' if tested != 1 else ''} tested; each fails at least "
                   "one requirement (see Rejected)"]
    for o in ranked[:2]:
        failed = [REQUIREMENT[r.name] for r in o.measures.requirements if r.state == "fails"]
        rec.would_change.append(f"{name(o)} would qualify only without its "
                                f"{' and '.join(failed)} problem"
                                + ("s" if len(failed) > 1 else "") + ".")
    return rec
