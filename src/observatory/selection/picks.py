"""Pick the open models to try out: up to eight, big and small.

- Your own results come first. A model that held up on your tests gets a place; one that fell short
  of your current model, or missed a critical test, does not. Neither says anything about any other
  model.
- Half of the other places go to the best public benchmark scores.
- The other half go to one model of each size, smallest first, so small ones get a chance: the
  recent one that the most hosts run. Most models have no public score, and those that do are
  mostly large.
- A second model from one family must be under half, or over twice, the size of the first.

This only decides who gets to try. The tests decide who is good.
"""

import re
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Literal

from observatory.contracts.catalog import CatalogModel
from observatory.selection.eligibility import Candidate, Eligibility
from observatory.selection.profile import Finding, Profile

FIELD = 8  # models in the tryout
PROVEN = 3  # at most this many places for models that already held up, to leave room for new ones
SIZES_B = (10, 40, 150, float("inf"))  # billions of parameters
SIZE_NAMES = ("Small", "Medium", "Large", "Very large")
RECENT = timedelta(days=365)
SAME_PRICE = 1.10  # hosts within 10% of the cheapest count as the same price
PRECISION_RANK = {"bf16": 3, "fp16": 3, "fp8": 2}
INDEPENDENT = "artificial_analysis.intelligence_index"


def lineage(m: CatalogModel) -> str:
    """The model family a pick represents: its base model's org, else its publisher."""
    org = (m.base_model.split("/", 1)[0] if m.base_model else m.family).lower()
    return re.sub(r"[-_]?(ai|org|inc|labs?)$", "", org) or org


@dataclass(frozen=True)
class Pick:
    candidate: Candidate
    way: Literal["yours", "score", "size"]  # the rule that gave it its place
    why: str  # the fact behind that rule, as shown
    score: float | None  # the public score, whether or not it decided anything
    risks: list[str]
    settings: list[str]  # how it should be run, e.g. "reasoning off"
    monthly_cost: float | None
    monthly_savings: float | None
    other_hosts: int

    @property
    def model(self) -> CatalogModel:
        return self.candidate.model


@dataclass(frozen=True)
class Skipped:
    model_id: str
    why: str


@dataclass
class Selection:
    picks: list[Pick] = field(default_factory=list)
    skipped: list[Skipped] = field(default_factory=list)
    shortfall: list[str] = field(default_factory=list)


def _host(options: list[Candidate]) -> Candidate:
    """Cheapest host; within 10% of it, prefer higher precision, then uptime."""
    cheapest = min(c.call_cost for c in options)
    close = [c for c in options if c.call_cost <= cheapest * SAME_PRICE]
    return sorted(close, key=lambda c: (-PRECISION_RANK.get(c.endpoint.precision or "", 0),
                                        -(c.endpoint.uptime_1d or 0), c.call_cost,
                                        c.endpoint.tag))[0]


def _independent(m: CatalogModel) -> float | None:
    return next((s.value for s in m.scores if s.name == INDEPENDENT), None)


def _size(m: CatalogModel) -> str:
    """A model's size in words, e.g. "Medium, 26B"."""
    if m.params_b is None:
        return "Size not published"
    name = next(n for n, top in zip(SIZE_NAMES, SIZES_B, strict=True) if m.params_b < top)
    return f"{name}, {round(m.params_b, 1 if m.params_b < 10 else None):g}B"


def _fell_short(f: Finding) -> str | None:
    """Why its own results rule a model out, or None. An answer that never came is not wrong."""
    if f.critical_failures:
        n = len(f.critical_failures)
        return f"missed the critical test{'s' if n > 1 else ''} {', '.join(f.critical_failures)}"
    if f.current_passed is not None and f.passed + f.errors < f.current_passed:
        return f"got {f.passed} of {f.cases} right; your model got {f.current_passed}"
    return None


def _too_alike(a: CatalogModel, b: CatalogModel) -> bool:
    """Same family and about the same size: trying both teaches little."""
    if lineage(a) != lineage(b):
        return False
    if a.params_b is None or b.params_b is None:
        return True
    return max(a.params_b, b.params_b) < 2 * min(a.params_b, b.params_b)


def choose(elig: Eligibility, prof: Profile) -> Selection:
    sel = Selection()
    by_model: dict[str, list[Candidate]] = {}
    for c in elig.eligible:
        by_model.setdefault(c.model.id, []).append(c)
    held_up: list[Finding] = []
    for f in prof.findings:
        if f.model not in by_model:
            continue
        if why := _fell_short(f):
            sel.skipped.append(Skipped(f.model, why))
            del by_model[f.model]
        elif f.passed:
            held_up.append(f)
    best = {mid: _host(options) for mid, options in by_model.items()}

    chosen: list[Candidate] = []
    proven: dict[str, Finding] = {}
    scored: set[str] = set()

    def take(c: Candidate) -> bool:
        family = [x.model for x in chosen if lineage(x.model) == lineage(c.model)]
        if c in chosen or len(family) == 2 or any(_too_alike(c.model, m) for m in family):
            return False
        chosen.append(c)
        return True

    def hosted(c: Candidate) -> tuple:
        """Recent first, then run by the most hosts, then cheapest."""
        day = c.model.released
        return (not (day and newest and day >= newest - RECENT), -len(by_model[c.model.id]),
                c.call_cost, c.model.id)

    newest = max((c.model.released for c in best.values() if c.model.released), default=None)

    # The most tests taken first: holding up on all of them says more than on the tryout alone.
    for f in sorted(held_up, key=lambda f: (-f.cases, -f.passed, best[f.model].call_cost)):
        if len(proven) < PROVEN and take(best[f.model]):
            proven[f.model] = f

    by_score = len(chosen) + (FIELD - len(chosen) + 1) // 2
    for c in sorted((c for c in best.values() if _independent(c.model) is not None),
                    key=lambda c: (-(_independent(c.model) or 0), c.call_cost, c.model.id)):
        if len(chosen) < by_score:
            if take(c):
                scored.add(c.model.id)

    # One of each size at a time, until the places or the models run out.
    ranked = sorted(best.values(), key=hosted)
    before = -1
    while before < len(chosen) < FIELD:
        before = len(chosen)
        for low, high in zip((0, *SIZES_B), SIZES_B, strict=False):
            if len(chosen) < FIELD:
                any(take(c) for c in ranked if low <= (c.model.params_b or 0) < high)

    def make(c: Candidate) -> Pick:
        m, e = c.model, c.endpoint
        risks = []
        others = len(by_model[m.id]) - 1
        if others == 0:
            risks.append("one host only: no fallback if it goes down")
        if e.precision and e.precision not in ("bf16", "fp16"):
            risks.append(f"served at {e.precision}, compressed from the original weights")
        rule = c.license_rule
        if rule is not None and rule.commercial == "restricted":
            risks.append(f"license {m.license}: {rule.note or 'restricted'}")
        if rule is not None and not rule.reviewed:
            risks.append(f"license rule for {m.license} not yet reviewed by a person")
        if m.gated:
            risks.append("weights are gated")
        if _independent(m) is None:
            risks.append("no independent quality score")
        settings = []
        if prof.needs_schema and e.structured_outputs:
            settings.append("schema-enforced JSON")
        if m.reasoning == "optional":
            settings.append("reasoning off")
        settings.append(f"pinned to {e.provider} at {e.precision or 'unknown precision'}, "
                        "no fallback hosts")
        monthly = c.call_cost * prof.calls_per_day * 30 if prof.calls_per_day else None
        savings = (prof.monthly_cost - monthly
                   if monthly is not None and prof.monthly_cost is not None else None)
        score = _independent(m)
        if f := proven.get(m.id):
            way, why = "yours", f"{f.passed} of {f.cases} right last time"
        elif m.id in scored:
            way, why = "score", f"Score {score:g}"
        else:
            way, why = "size", _size(m)
        return Pick(c, way, why, score, risks, settings, monthly, savings, others)

    sel.picks = [make(c) for c in sorted(chosen,
                                         key=lambda c: (c.call_cost, c.model.id))]
    if not sel.picks:
        sel.shortfall.append(
            "Every open model that fits this job has already been tested and fell short."
            if sel.skipped else "No open model fits this job.")
        if top := list(elig.by_rule().items())[:3]:
            sel.shortfall.append("Most were ruled out by: "
                                 + ", ".join(f"{rule} ({n})" for rule, n in top) + ".")
    return sel
