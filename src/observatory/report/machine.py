"""Versioned JSON for agents (M6.5). Built from the same objects the terminal reports use, with
the same helper functions for every sentence, so the two views cannot disagree."""

from collections import Counter
from typing import Literal

from pydantic import BaseModel, ConfigDict

from observatory.contracts import Project
from observatory.report.recommendation import build_view, criteria, misses
from observatory.report.terminal import _fail_line, build, evidence_limits, notices

VERSION = "1"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RunInfo(_Model):
    id: str
    workload: str
    split: str
    status: str
    cases: int
    repeats: int
    planned: int
    sent: int
    spent_usd: float
    budget_usd: float | None
    offline: bool
    skipped_unconfirmed: int
    raw: str  # every request and response, as sent and received


class FailedCase(_Model):
    id: str
    detail: str


class Failure(_Model):
    category: str | None
    count: int
    graded: bool  # False for infrastructure failures: no answer to grade
    cases: list[FailedCase]


class VsCurrent(_Model):
    fixed: int
    broken: int
    net: int
    comparable: int
    incomplete: int
    format_only_fixed: int
    format_only_broken: int
    critical_failures: list[str]


class NextTest(_Model):
    name: str
    why: str


class ScreenDeployment(_Model):
    id: str
    name: str
    role: Literal["current", "candidate"]
    status: str
    cases: int
    passed: int
    graded: int
    errors: int
    p50_first_content_ms: float | None
    p50_total_ms: float | None
    cost_per_case: float | None
    cost_per_pass: float | None
    unstable: list[str]
    failures: list[Failure]
    vs_current: VsCurrent | None
    takeaway: str | None
    next_tests: list[NextTest]


class ScreenReport(_Model):
    version: Literal["1"] = VERSION
    kind: Literal["screen", "probe"] = "screen"
    run: RunInfo
    current: str
    deployments: list[ScreenDeployment]
    notices: list[str]
    evidence_limits: list[str]


def _run_info(project: Project, run, *, planned: int, sent: int, spent: float,
              offline: bool) -> RunInfo:
    return RunInfo(id=run.id, workload=run.workload_id, split=run.split, status=run.status,
                   cases=len(run.case_ids), repeats=run.repeats, planned=planned, sent=sent,
                   spent_usd=spent, budget_usd=run.budget_usd, offline=offline,
                   skipped_unconfirmed=run.skipped_unconfirmed,
                   raw=str(project.root / "runs" / run.id / "raw"))


def screen_report(project: Project, run_id: str) -> ScreenReport:
    rep = build(project, run_id)
    view = rep.view
    deployments = []
    for d, row in rep.rows.items():
        failing = [g for g in view.grades[d] if g.outcome != "pass"]
        counts = Counter(g.category for g in failing)
        failures = [Failure(category=cat, count=n, graded=cat != "infrastructure_failure",
                            cases=[FailedCase(id=g.case_id, detail=_fail_line(
                                view.cases[g.case_id], view.results[d][g.case_id]))
                                for g in failing if g.category == cat])
                    for cat, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0] or ""))]
        p = rep.pairs.get(d)
        vs = None if p is None else VsCurrent(
            fixed=p.fixed, broken=p.broken, net=p.net, comparable=p.comparable,
            incomplete=p.incomplete, format_only_fixed=rep.format_only_fixes(d),
            format_only_broken=rep.format_only(d), critical_failures=p.critical_failures)
        deployments.append(ScreenDeployment(
            id=d, name=rep.names[d], role="current" if d == rep.incumbent else "candidate",
            status=row.status, cases=row.cases, passed=row.passed, graded=row.graded,
            errors=row.errors, p50_first_content_ms=row.p50_first_content_ms,
            p50_total_ms=row.p50_total_ms, cost_per_case=row.cost_per_case,
            cost_per_pass=row.cost_per_pass,
            unstable=[cid for cid, r in view.results[d].items() if r.unstable],
            failures=failures, vs_current=vs, takeaway=rep.takeaways.get(d),
            next_tests=[NextTest(name=n, why=w) for n, w in rep.next_steps.get(d, [])]))
    return ScreenReport(
        kind="probe" if rep.run.kind == "probe" else "screen",
        run=_run_info(project, rep.run, planned=rep.planned, sent=rep.sent,
                      spent=rep.spent_usd, offline=rep.offline),
        current=rep.incumbent, deployments=deployments, notices=notices(rep),
        evidence_limits=evidence_limits(rep))


class RequirementOut(_Model):
    name: str
    state: str  # meets, fails or uncertain
    value: float | None
    limit: float | None
    interval: tuple[float, float] | None
    detail: str
    needed: int | None  # cases that would settle it, if the rates held
    lean: str | None


class OptionOut(_Model):
    name: str
    deployment_id: str
    hybrid: bool
    state: str
    fails: list[str]
    open: list[str]
    cases: int
    passed: int
    errors: int
    cost_usd: float | None
    cost_per_success: float | None
    p95_ms: float | None
    requirements: list[RequirementOut]


class AcceptanceOut(_Model):
    min_quality: float
    max_loss: float
    max_critical_rate: float
    max_p95_ms: float | None
    goal: str
    min_improvement: float
    confidence: float
    criteria: list[str]


class MissOut(_Model):
    deployment_id: str
    case: str
    what: str


class VerifyReport(_Model):
    version: Literal["1"] = VERSION
    kind: Literal["verify"] = "verify"
    run: RunInfo
    plan: str | None
    screen_run: str | None
    current: str
    finalists: list[str]
    variants: dict[str, str]  # finalist -> the investigated change it ran with
    disposition: str
    label: str
    headline: str
    best: str | None
    runner_up: str | None
    leaning: str | None
    reasons: list[str]
    would_change: list[str]
    rejections: dict[str, list[str]]
    acceptance: AcceptanceOut
    options: list[OptionOut]
    misses: list[MissOut]
    notes: list[str]
    revised: bool


def verify_report(project: Project, run_id: str, *, revised: bool = False) -> VerifyReport:
    v = build_view(project, run_id, revised=revised)
    rec, m, run, a = v.rec, v.measures, v.run, v.measures.acceptance
    from observatory.runner.store import Store
    store = Store(project.root / "runs" / "observatory.db")
    try:
        spent = 0.0 if v.offline else store.spent(run_id)
    finally:
        store.close()
    sent = len({(t.case_id, t.deployment_id, t.repetition)
                for ts in v.results.trials.values() for t in ts})
    options = []
    for o in rec.options:
        dm = o.measures
        options.append(OptionOut(
            name=v.name(o.name), deployment_id=o.name, hybrid=o.hybrid, state=o.state,
            fails=o.fails, open=o.open, cases=dm.cases, passed=dm.passed, errors=dm.errors,
            cost_usd=dm.cost_usd, cost_per_success=dm.cost_per_success, p95_ms=dm.p95_ms,
            requirements=[RequirementOut(name=r.name, state=r.state, value=r.value,
                                         limit=r.limit, interval=r.interval, detail=r.detail,
                                         needed=r.needed, lean=r.lean)
                          for r in dm.requirements]))
    return VerifyReport(
        run=_run_info(project, run, planned=len(run.case_ids) * len(run.deployment_ids)
                      * run.repeats, sent=sent, spent=spent, offline=v.offline),
        plan=v.plan.id if v.plan else None,
        screen_run=v.plan.screen_run if v.plan else None,
        current=m.current.deployment_id,
        finalists=[f.deployment_id for f in v.plan.finalists] if v.plan else [],
        variants={f.deployment_id: f.variant for f in v.plan.finalists if f.variant}
        if v.plan else {},
        disposition=rec.disposition, label=rec.label, headline=rec.headline, best=rec.best,
        runner_up=rec.runner_up, leaning=v.leaning, reasons=rec.reasons,
        would_change=rec.would_change, rejections=rec.rejections,
        acceptance=AcceptanceOut(min_quality=a.min_quality, max_loss=a.max_loss,
                                 max_critical_rate=a.max_critical_rate,
                                 max_p95_ms=a.max_p95_ms, goal=a.goal,
                                 min_improvement=a.min_improvement, confidence=a.confidence,
                                 criteria=criteria(a)),
        options=options,
        misses=[MissOut(deployment_id=x.who, case=x.case_id, what=x.what)
                for rows in misses(v).values() for x in rows],
        notes=v.notes, revised=v.revised)


def report_json(project: Project, run_id: str, *, revised: bool = False) -> str:
    from observatory.runner.store import Store
    store = Store(project.root / "runs" / "observatory.db")
    try:
        kind = store.get_run(run_id).kind
    finally:
        store.close()
    if kind == "investigate":
        from observatory.investigations.report import investigation_report
        return investigation_report(project, run_id).model_dump_json(indent=2) + "\n"
    out = (verify_report(project, run_id, revised=revised) if kind == "verify"
           else screen_report(project, run_id))
    return out.model_dump_json(indent=2) + "\n"


class PlanDeploymentOut(_Model):
    id: str
    name: str
    provider: str
    model: str
    destination: str
    requests: int
    typical_usd: float
    ceiling_usd: float


class Totals(_Model):
    requests: int
    typical_usd: float
    ceiling_usd: float
    budget_usd: float | None


class Message(_Model):
    role: str
    content: str  # cut to a preview; the full prompt goes in the raw request


class SamplePayload(_Model):
    deployment: str
    case: str
    messages: list[Message]


class PlanSummary(_Model):
    id: str
    kind: str
    workload: str
    split: str
    case_ids: list[str]
    repeats: int
    max_output_tokens: int


class PlanOut(_Model):
    version: Literal["1"] = VERSION
    kind: Literal["plan"] = "plan"
    plan: PlanSummary
    deployments: list[PlanDeploymentOut]
    totals: Totals
    leaves_machine: bool
    destinations: list[str]
    files_sent: list[str]  # repo files whose full contents go into prompts
    sample_payload: SamplePayload | None
    warnings: list[str]
    path: str | None
    next: list[str]
    investigation: dict | None = None  # test, arms, what changes per case, cases not changed


def plan_out(plan, project: Project, *, path: str | None, next: list[str]) -> PlanOut:
    from observatory.plan import sample_payload
    by_id = {d.id: d for d in project.deployments}
    sample = sample_payload(plan, project)
    return PlanOut(
        plan=PlanSummary(id=plan.id, kind=plan.kind, workload=plan.workload, split=plan.split,
                         case_ids=plan.case_ids, repeats=plan.repeats,
                         max_output_tokens=plan.max_output_tokens),
        deployments=[PlanDeploymentOut(
            id=d.id, name=by_id[d.id].display_name if d.id in by_id else d.id,
            provider=d.provider, model=d.model, destination=d.destination,
            requests=d.requests, typical_usd=d.typical_usd, ceiling_usd=d.ceiling_usd)
            for d in plan.deployments],
        totals=Totals(requests=plan.requests, typical_usd=plan.typical_usd,
                      ceiling_usd=plan.ceiling_usd, budget_usd=plan.budget_usd),
        leaves_machine=bool(plan.remote),
        destinations=sorted({d.destination for d in plan.remote}),
        files_sent=plan.files_sent if plan.remote else [],
        sample_payload=None if sample is None else SamplePayload(
            deployment=sample[0], case=sample[1],
            messages=[Message(role=r, content=c) for r, c in sample[2]]),
        warnings=plan.warnings, path=path, next=next,
        investigation=plan.investigation.model_dump() if plan.investigation else None)


class ProbeResultOut(_Model):
    deployment_id: str
    name: str
    verdict: Literal["passed", "rule_out", "not_probed"]
    problems: list[str]
    schema_checked: bool


class ProbeOut(_Model):
    version: Literal["1"] = VERSION
    kind: Literal["probe_results"] = "probe_results"
    run_id: str
    workload: str
    cases: list[str]
    results: list[ProbeResultOut]
    measured_facts: int
    measured_path: str
    raw: str


class ProfileOut(_Model):
    task_type: str
    confirmed_cases: int
    dev_cases: int
    holdout_cases: int
    needs_json: bool
    needs_schema: bool
    needs_tools: bool
    context_needed: int
    current_model: str
    current_cost_per_call: float | None
    current_cost_source: str | None
    calls_per_day: int | None
    monthly_cost: float | None
    failure_modes: dict[str, int]


class EvidenceOut(_Model):
    tier: str  # own, independent, self_reported or proxy
    label: str
    value: float


class PickOut(_Model):
    role: str
    model_id: str
    name: str
    host: str
    precision: str | None
    input_per_mtok: float | None
    output_per_mtok: float | None
    other_hosts: int
    monthly_cost: float | None
    monthly_savings: float | None
    hypothesis: str
    reasons: list[str]
    evidence: list[EvidenceOut]
    risks: list[str]
    settings: list[str]
    deployment_id: str  # the id `candidates --add` would write


class SkippedOut(_Model):
    model_id: str
    reason: str


class CandidatesOut(_Model):
    version: Literal["1"] = VERSION
    kind: Literal["candidates"] = "candidates"
    workload: str
    profile: ProfileOut
    eligible: int
    excluded: int
    excluded_by_rule: dict[str, int]
    picks: list[PickOut]
    skipped: list[SkippedOut]
    shortfall: list[str]
    warnings: list[str]
    next: list[str]


def candidates_out(prof, elig, sel, warnings: list[str], *, schema: dict | None) -> CandidatesOut:
    from observatory.selection.deploy import deployment_for
    picks = []
    for p in sel.picks:
        e = p.candidate.endpoint
        picks.append(PickOut(
            role=p.role, model_id=p.model.id, name=p.model.name, host=e.provider,
            precision=e.precision, input_per_mtok=e.input_per_mtok,
            output_per_mtok=e.output_per_mtok, other_hosts=p.other_hosts,
            monthly_cost=p.monthly_cost, monthly_savings=p.monthly_savings,
            hypothesis=p.hypothesis, reasons=p.reasons,
            evidence=[EvidenceOut(tier=x.tier, label=x.label, value=x.value)
                      for x in p.evidence],
            risks=p.risks, settings=p.settings,
            deployment_id=deployment_for(p, prof, schema=schema).id))
    return CandidatesOut(
        workload=prof.workload_id,
        profile=ProfileOut(
            task_type=prof.task_type, confirmed_cases=prof.confirmed_cases,
            dev_cases=prof.dev_cases, holdout_cases=prof.holdout_cases,
            needs_json=prof.needs_json, needs_schema=prof.needs_schema,
            needs_tools=prof.needs_tools, context_needed=prof.context_needed,
            current_model=prof.incumbent_model,
            current_cost_per_call=prof.incumbent_cost_per_call,
            current_cost_source=prof.incumbent_cost_source,
            calls_per_day=prof.calls_per_day, monthly_cost=prof.monthly_cost,
            failure_modes=prof.failure_modes),
        eligible=len(elig.eligible), excluded=len(elig.excluded),
        excluded_by_rule=elig.by_rule(), picks=picks,
        skipped=[SkippedOut(model_id=x.model_id, reason=x.reason) for x in sel.skipped],
        shortfall=sel.shortfall, warnings=warnings,
        next=[f"observatory candidates --workload {prof.workload_id} --add"] if picks else [])
