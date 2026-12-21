"""Plan an investigation: which cases each arm sends, what changes in each, and the cost.

The baseline ("none") and the change run in the same run on the same cases, so drift and
run-to-run variation are held fixed. Dev cases only: the holdout stays unseen.
"""

from collections.abc import Callable

from observatory.contracts import Case, Project
from observatory.plan import Arm, Investigation, Plan, PlanError, build_plan
from observatory.runner.estimate import estimate
from observatory.runner.render import case_inputs, render

from .interventions import Change, NotApplicable, distractor, position, retrieval, schema_mode

TESTS = ("position", "distractor", "retrieval", "schema_mode")
ACTIONABLE = ("retrieval", "schema_mode")  # changes an app can make, so they can be verified


def changes(test: str, case: Case, inputs: dict[str, str],
            field: str | None = None) -> list[Change] | NotApplicable:
    run: dict[str, Callable[[], list[Change] | NotApplicable]] = {
        "position": lambda: position(case, inputs),
        "distractor": lambda: distractor(case, inputs),
        "retrieval": lambda: retrieval(case, inputs, field or ""),
        "schema_mode": lambda: schema_mode(case, inputs),
    }
    return run[test]()


def parse(intervention: str) -> tuple[str, str | None]:
    """The test and field behind an intervention id: retrieval:service -> (retrieval,
    service); position:50 -> (position, None)."""
    test, _, rest = intervention.partition(":")
    return test, rest if test == "retrieval" else None


def arm_changes(project: Project, plan: Plan) -> dict[tuple[str, str], Change]:
    """Every (intervention, case) change the plan froze, rebuilt from today's files. The plan's
    case hashes guarantee the files are the ones it was made from. A case the change cannot
    alter has no entry and is sent as it is."""
    inv = plan.investigation
    assert inv is not None
    cases = {c.id: c for c in project.cases[plan.workload].cases}
    out: dict[tuple[str, str], Change] = {}
    for arm in inv.arms:
        if arm.intervention == "none":
            continue
        test, field = parse(arm.intervention)
        for cid in arm.case_ids:
            result = changes(test, cases[cid], case_inputs(cases[cid], project.repo), field)
            if isinstance(result, list):
                out.update({(c.intervention, cid): c for c in result
                            if c.intervention == arm.intervention})
    return out


def priced(project: Project, plan: Plan) -> Plan:
    """The plan with each deployment's requests and cost counted from what its arms send."""
    inv = plan.investigation
    assert inv is not None
    built = arm_changes(project, plan)
    workload = project.workload(plan.workload)
    cases = {c.id: c for c in project.cases[plan.workload].cases}
    deployments = {d.id: d for d in project.deployments}
    out = []
    for pd in plan.deployments:
        d = deployments[pd.id]
        typical = ceiling = 0.0
        n = 0
        for arm in inv.arms:
            if arm.deployment_ids is not None and d.id not in arm.deployment_ids:
                continue
            for cid in arm.case_ids:
                ch = built.get((arm.intervention, cid))
                request, _ = render(workload, cases[cid], d, project.repo,
                                    max_tokens=plan.max_output_tokens,
                                    inputs=ch.inputs if ch else None,
                                    params=ch.params if ch else None)
                e = estimate(request, d)
                typical += (e.typical_usd or 0.0) * plan.repeats
                ceiling += (e.ceiling_usd or 0.0) * plan.repeats
                n += plan.repeats
        out.append(pd.model_copy(update={"requests": n, "typical_usd": typical,
                                         "ceiling_usd": ceiling}))
    warnings = [w for w in plan.warnings if "worst-case ceiling" not in w]
    total = sum(x.ceiling_usd for x in out)
    if plan.budget_usd is not None and total > plan.budget_usd:
        warnings.append(f"the budget (${plan.budget_usd:.4f}) is below the worst-case ceiling "
                        f"(${total:.4f}); the run may pause before it finishes")
    return plan.model_copy(update={"deployments": out, "warnings": warnings})


def _source(project: Project, run_id: str):
    from observatory.runner.store import Store
    store = Store(project.root / "runs" / "observatory.db")
    try:
        return store.get_run(run_id)
    except KeyError as e:
        raise PlanError(f"no run {run_id}") from e
    finally:
        store.close()


def build_investigation_plan(project: Project, source_run: str, test: str, deployment_id: str,
                             *, field: str | None = None, budget_usd: float | None,
                             max_output_tokens: int | None = None) -> Plan:
    if test not in TESTS:
        raise PlanError(f"no test '{test}'; tests: {', '.join(TESTS)} (and input_integrity, "
                        "which sends nothing)")
    if test == "retrieval" and not field:
        raise PlanError("retrieval needs --field: the request field to filter records on")
    run = _source(project, source_run)
    if run.split != "dev" or run.kind not in ("screen", "investigate"):
        raise PlanError(f"run {source_run} is a {run.kind} run on the {run.split} split; "
                        "investigations use dev cases only, from a screen")
    if deployment_id not in run.deployment_ids:
        raise PlanError(f"{deployment_id} is not in run {source_run}; it has "
                        f"{', '.join(run.deployment_ids)}")
    d = next(x for x in project.deployments if x.id == deployment_id)
    if test == "schema_mode" and "response_format" in d.params:
        raise PlanError(f"{deployment_id} already sends a response_format; schema mode would "
                        "change nothing")

    cases = {c.id: c for c in project.cases[run.workload_id].cases}
    applicable: list[str] = []
    not_applicable: dict[str, str] = {}
    what: dict[str, dict[str, str]] = {}
    dropped: dict[str, list[str]] = {}
    for cid in run.case_ids:
        c = cases.get(cid)
        if c is None or not c.confirmed or c.split != "dev":
            not_applicable[cid] = "no longer a confirmed dev case"
            continue
        result = changes(test, c, case_inputs(c, project.repo), field)
        if isinstance(result, NotApplicable):
            not_applicable[cid] = result.reason
            continue
        applicable.append(cid)
        for ch in result:
            what.setdefault(ch.intervention, {})[cid] = ch.what
            if ch.target_dropped:
                dropped.setdefault(ch.intervention, []).append(cid)
    if not applicable:
        reasons = sorted(set(not_applicable.values()))
        raise PlanError(f"no case in run {source_run} can be changed by {test}: "
                        + "; ".join(reasons))

    cap = max_output_tokens or run.max_output_tokens
    base = build_plan(project, run.workload_id, split="dev", deployment_ids=[deployment_id],
                      max_output_tokens=cap, budget_usd=budget_usd, case_ids=applicable,
                      kind="investigate")
    arms = [Arm(intervention="none", case_ids=base.case_ids)] + [
        Arm(intervention=iv, case_ids=[c for c in base.case_ids if c in what[iv]])
        for iv in what]
    inv = Investigation(test=test, source_run=source_run, deployment=deployment_id,
                        field=field, arms=arms, what=what, not_applicable=not_applicable,
                        target_dropped=dropped)
    return priced(project, base.model_copy(update={"investigation": inv}))
