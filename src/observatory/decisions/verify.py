"""Verify: the finalists and the current model on the untouched holdout (SPEC §7).

The plan freezes the acceptance criteria and the finalists' settings. It also records
whether earlier holdout results could have shaped this run: a finalist changed since an
earlier holdout run, a changed prompt, or a moved bar. Such a holdout is spent and cannot
support a pilot.
"""

from observatory.contracts import Project, Workload
from observatory.plan import Finalist, Plan, PlanError, _hash, build_plan, load_plan
from observatory.runner.store import Store

__all__ = ["Finalist", "build_verify_plan", "holdout_spent"]


def _runs(project: Project):
    db = project.root / "runs" / "observatory.db"
    if not db.exists():
        return []
    store = Store(db)
    try:
        return store.list_runs()
    finally:
        store.close()


def holdout_spent(project: Project, w: Workload, plan: Plan) -> list[str]:
    reasons: list[str] = []
    criteria = w.acceptance.model_dump() if w.acceptance else None
    for run in _runs(project):
        if run.kind != "verify" or run.workload_id != w.id or run.plan_id is None:
            continue
        path = project.root / "plans" / f"{run.plan_id}.yaml"
        if not path.exists():
            continue
        earlier = load_plan(path)
        if earlier.acceptance != criteria:
            reasons.append(f"the acceptance criteria changed since holdout run {run.id}")
        if earlier.request_hash != _hash(w.request):
            reasons.append(f"the prompt changed since holdout run {run.id}")
        before = {d.id: d.settings_hash for d in earlier.deployments}
        for d in plan.deployments:
            if d.id in before and before[d.id] != d.settings_hash:
                reasons.append(f"{d.id} changed since holdout run {run.id}")
    return list(dict.fromkeys(reasons))


def build_verify_plan(project: Project, screen_run: str, finalists: list[Finalist], *,
                      budget_usd: float | None, max_output_tokens: int = 512,
                      repeats: int = 1) -> Plan:
    runs = {r.id: r for r in _runs(project)}
    screen = runs.get(screen_run)
    if screen is None:
        raise PlanError(f"no run {screen_run}")
    if screen.kind != "screen":
        raise PlanError(f"run {screen_run} is a {screen.kind} run, not a screen")
    w = project.workload(screen.workload_id)
    if w.acceptance is None:
        raise PlanError(f"workload {w.id} has no acceptance criteria. Add them to "
                        "workloads.yaml before verifying: the bar is set before the holdout "
                        "is seen (SPEC §7)")
    if not finalists:
        raise PlanError("name at least one finalist")
    inc = project.incumbent.id
    for f in finalists:
        if f.variant is not None:
            raise PlanError("finalist variants come from an investigation (milestone 4); "
                            "verify the deployment as it is")
        if f.deployment_id == inc:
            raise PlanError(f"{inc} is the current model, not a finalist")
        if f.deployment_id not in screen.deployment_ids:
            raise PlanError(f"{f.deployment_id} was not in screen run {screen_run}")
    plan = build_plan(project, w.id, split="holdout",
                      deployment_ids=[inc, *(f.deployment_id for f in finalists)],
                      budget_usd=budget_usd, max_output_tokens=max_output_tokens,
                      repeats=repeats, kind="verify")
    plan = plan.model_copy(update={
        "screen_run": screen_run, "finalists": list(finalists),
        "acceptance": w.acceptance.model_dump(), "request_hash": _hash(w.request)})
    spent = holdout_spent(project, w, plan)
    return plan.model_copy(update={
        "holdout_spent": spent,
        "warnings": [*plan.warnings, *(f"holdout spent: {s}" for s in spent)]})
