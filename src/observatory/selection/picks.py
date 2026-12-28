"""Pick three candidates, each a stated hypothesis from a different lineage.

- strongest: the best general-capability evidence under the constraints. If it fails,
  keep the current model.
- best_value: a targeted retest (a model that knew the answers but broke the format, now
  with schema-enforced JSON), else the most evidence per dollar.
- cheapest: the lowest cost above a size floor. The floor rises above any model that
  already made one of the workload's critical errors.

No blended score: each role has its own rule, and evidence is labelled by tier.
"""

import re
from dataclasses import dataclass, field
from typing import Literal

from observatory.contracts.catalog import CatalogModel, LicensesFile
from observatory.selection.eligibility import Candidate, Eligibility
from observatory.selection.profile import Finding, Profile

SIZE_FLOOR_B = {"classification": 3.0, "extraction": 7.0, "retrieval_qa": 7.0, "agentic": 14.0}
SAME_PRICE = 1.10  # hosts within 10% of the cheapest count as the same price
PRECISION_RANK = {"bf16": 3, "fp16": 3, "fp8": 2}
RETEST_KNEW = 0.75  # a format-only failure is retested when it knew this share of answers
INDEPENDENT = "artificial_analysis.intelligence_index"

Role = Literal["strongest", "best_value", "cheapest"]
HYPOTHESIS: dict[str, str] = {
    "strongest": "If the strongest eligible model fails too, keep the current model.",
    "best_value": "Enough quality for this workload at a fraction of the cost.",
    "cheapest": "The task is easy enough for a small, cheap model.",
}


def lineage(m: CatalogModel) -> str:
    """The model family a pick represents: its base model's org, else its publisher."""
    org = (m.base_model.split("/", 1)[0] if m.base_model else m.family).lower()
    return re.sub(r"[-_]?(ai|org|inc|labs?)$", "", org) or org


@dataclass(frozen=True)
class Evidence:
    tier: Literal["own", "independent", "self_reported", "proxy"]
    label: str
    value: float


@dataclass(frozen=True)
class Pick:
    role: Role
    candidate: Candidate
    hypothesis: str
    evidence: list[Evidence]
    reasons: list[str]
    risks: list[str]
    settings: list[str]  # how it should be run, e.g. "schema-enforced JSON"
    monthly_cost: float | None
    monthly_savings: float | None
    other_hosts: int

    @property
    def model(self) -> CatalogModel:
        return self.candidate.model


@dataclass(frozen=True)
class Skipped:
    model_id: str
    reason: str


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


def _evidence(m: CatalogModel, finding: Finding | None, retest: bool) -> list[Evidence]:
    out: list[Evidence] = []
    if finding is not None and retest:
        knew = finding.passed + finding.format_only
        out.append(Evidence("own", f"knew {knew}/{finding.cases} answers in {finding.run_id} "
                                   f"({finding.format_only} only in the wrong format)",
                            knew / finding.cases))
    elif finding is not None and finding.cases:
        current = (f", current model {finding.current_passed}/{finding.cases}"
                   if finding.current_passed is not None else "")
        out.append(Evidence("own", f"passed {finding.passed}/{finding.cases} in "
                                   f"{finding.run_id}{current}",
                            finding.passed / finding.cases))
    score = _independent(m)
    if score is not None:
        out.append(Evidence("independent", f"Artificial Analysis intelligence index {score:g}",
                            score))
    for s in m.scores:
        if s.tier == "self_reported":
            out.append(Evidence("self_reported", f"{s.name} {s.value:g} (model card)", s.value))
    if m.params_b is not None:
        out.append(Evidence("proxy", f"{m.params_b:g}B parameters (size is only a proxy)",
                            m.params_b))
    return out


def _strength(m: CatalogModel) -> tuple:
    score = _independent(m)
    return (score is not None, score or 0.0, m.params_b or 0.0,
            m.released.isoformat() if m.released else "", m.id)


def choose(elig: Eligibility, prof: Profile, *, licenses: LicensesFile) -> Selection:
    sel = Selection()
    by_model: dict[str, list[Candidate]] = {}
    for c in elig.eligible:
        by_model.setdefault(c.model.id, []).append(c)
    findings = {f.model: f for f in prof.findings}

    # Targeting from earlier runs.
    retests: set[str] = set()
    floor = SIZE_FLOOR_B.get(prof.task_type, 7.0)
    floor_reason = f"at least {floor:g}B parameters for {prof.task_type}"
    above_floor = False  # True once a screened model set the floor: picks must be larger
    critical = set(prof.critical_errors)
    for model_id, f in findings.items():
        wrong = {k: v for k, v in f.categories.items() if k != "bad_format"}
        knew = (f.passed + f.format_only) / f.cases if f.cases else 0.0
        missed = f.critical_failures
        if not missed and not wrong and f.format_only and knew >= RETEST_KNEW:
            retests.add(model_id)
            continue
        hits = sorted(critical & set(wrong))
        lost = f.current_passed is not None and f.passed < f.current_passed
        if hits or missed or lost:
            summary = ", ".join(f"{n} {k}" for k, n in sorted(wrong.items()))
            why = (f"made {', '.join(hits)} errors" if hits else
                   f"missed critical test{'s' if len(missed) > 1 else ''} {', '.join(missed)}"
                   if missed else
                   f"lost to the current model: {f.passed}/{f.cases} vs current model "
                   f"{f.current_passed}/{f.cases}")
            sel.skipped.append(Skipped(model_id, f"already screened in {f.run_id}: {why}"
                                       + (f" ({summary})" if hits else "")))
            options = by_model.pop(model_id, [])
            size = options[0].model.params_b if options else None
            if size is not None and hits and size >= floor:
                floor, above_floor = size, True
                floor_reason = (f"larger than {size:g}B: {model_id} ({size:g}B) made "
                                f"{', '.join(hits)} errors in {f.run_id}")

    best = {mid: _host(opts) for mid, opts in by_model.items()}
    used: set[str] = set()

    def make(role: Role, c: Candidate, reasons: list[str]) -> Pick:
        m, e = c.model, c.endpoint
        retest = m.id in retests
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
        if _independent(m) is None and m.id not in findings:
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
        return Pick(role, c, HYPOTHESIS[role], _evidence(m, findings.get(m.id), retest),
                    reasons, risks, settings, monthly, savings, others)

    def free(c: Candidate) -> bool:
        return lineage(c.model) not in used

    # 1. Strongest.
    pool = sorted((c for c in best.values() if free(c)), key=lambda c: _strength(c.model),
                  reverse=True)
    if pool:
        c = pool[0]
        why = ("highest independent quality score among eligible endpoints"
               if _independent(c.model) is not None
               else "largest eligible model (no independent scores among the eligible)")
        sel.picks.append(make("strongest", c, [why]))
        used.add(lineage(c.model))

    # 2. Cheapest viable.
    def big_enough(m: CatalogModel) -> bool:
        if m.params_b is None:
            return False
        return m.params_b > floor if above_floor else m.params_b >= floor

    pool = sorted((c for c in best.values() if free(c) and big_enough(c.model)),
                  key=lambda c: (c.call_cost, c.model.id))
    if pool:
        c = pool[0]
        sel.picks.append(make("cheapest", c, [f"lowest cost per call with {floor_reason}"]))
        used.add(lineage(c.model))

    # 3. Best evidence per dollar: a targeted retest first.
    targeted = sorted((best[mid] for mid in retests if mid in best and free(best[mid])),
                      key=lambda c: (c.call_cost, c.model.id))
    if targeted:
        c = targeted[0]
        f = findings[c.model.id]
        sel.picks.append(make("best_value", c, [
            f"knew {f.passed + f.format_only}/{f.cases} answers in {f.run_id} but broke the "
            "output format; retest with schema-enforced JSON"]))
        used.add(lineage(c.model))
    else:
        low = min((p.candidate.call_cost for p in sel.picks), default=0.0)
        high = max((p.candidate.call_cost for p in sel.picks), default=float("inf"))
        rest = [c for c in best.values() if free(c)]
        band = [c for c in rest if low <= c.call_cost <= high] or rest
        scored = [c for c in band if _independent(c.model) is not None]
        if scored:
            c = max(scored, key=lambda c: (_independent(c.model) / c.call_cost, c.model.id))
            why = "most independent quality score per dollar"
        else:
            sized = [c for c in band if c.model.params_b]
            c = max(sized, key=lambda c: (c.model.params_b / c.call_cost, c.model.id)) \
                if sized else None
            why = "most parameters per dollar (no independent scores; size is only a proxy)"
        if c is not None:
            sel.picks.append(make("best_value", c, [why]))
            used.add(lineage(c.model))

    order = {"strongest": 0, "best_value": 1, "cheapest": 2}
    sel.picks.sort(key=lambda p: order[p.role])
    if len(sel.picks) < 3:
        lineages = {lineage(c.model) for c in best.values()}
        sel.shortfall.append(
            f"only {len(lineages)} lineage{'s' if len(lineages) != 1 else ''} among "
            f"{len(best)} eligible model{'s' if len(best) != 1 else ''}: "
            "three distinct picks are not possible")
        top = list(elig.by_rule().items())[:3]
        if top:
            sel.shortfall.append("most endpoints were excluded by: "
                                 + ", ".join(f"{rule} ({n})" for rule, n in top))
    return sel
