"""Verify: the finalists and the current model on the untouched holdout (SPEC §7).

The plan freezes the acceptance criteria and the finalists' settings. It also records
whether earlier holdout results could have shaped this run: a finalist changed since an
earlier holdout run, a changed prompt, or a moved bar. Such a holdout is spent and cannot
support a pilot.

Exposure is tracked by group across run types: once any case of a holdout group has been
sent in a screen or a probe, the whole group is left out of verification. Groups never sent
before are fresh and still count.
"""

from observatory.contracts import Project, Workload
from observatory.plan import Finalist, Plan, PlanError, _hash, build_plan, load_plan
from observatory.runner.store import Store

__all__ = ["Finalist", "build_verify_plan", "contamination", "exposure", "holdout_spent"]


def _runs(project: Project):
    db = project.root / "runs" / "observatory.db"
    if not db.exists():
        return []
    store = Store(db)
    try:
        return store.list_runs()
    finally:
        store.close()


def exposure(project: Project, workload_id: str, *, before: str | None = None
             ) -> dict[str, str]:
    """Holdout groups already sent in a screen or probe run: group -> where first seen.

    With `before`, only runs started before that run count.
    """
    holdout = {c.id: c.group for c in project.cases[workload_id].cases
               if c.split == "holdout"}
    found: dict[str, str] = {}
    for run in _runs(project):
        if run.id == before:
            break
        if run.workload_id != workload_id or run.kind == "verify":
            continue
        for cid in run.case_ids:
            group = holdout.get(cid)
            if group is not None and group not in found:
                found[group] = f"{cid} in {run.kind} run {run.id}"
    return found


def contamination(project: Project, run_id: str) -> list[str]:
    """Why a verify run's holdout was not fresh when it ran: groups seen in earlier runs."""
    run = next((r for r in _runs(project) if r.id == run_id), None)
    if run is None or run.kind != "verify":
        return []
    groups = {c.group for c in project.cases[run.workload_id].cases if c.id in run.case_ids}
    seen = exposure(project, run.workload_id, before=run_id)
    return [f"group {g} was seen before this run: {where}"
            for g, where in seen.items() if g in groups]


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
    seen = exposure(project, w.id)
    fresh = [c.id for c in project.cases[w.id].cases
             if c.split == "holdout" and c.confirmed and c.group not in seen]
    if not fresh:
        raise PlanError("no unseen holdout groups: every one was sent in an earlier screen or "
                        f"probe ({'; '.join(f'{g}: {x}' for g, x in seen.items())}). Add fresh, "
                        "confirmed holdout groups to verify")
    plan = build_plan(project, w.id, split="holdout",
                      deployment_ids=[inc, *(f.deployment_id for f in finalists)],
                      budget_usd=budget_usd, max_output_tokens=max_output_tokens,
                      repeats=repeats, case_ids=fresh, kind="verify")
    left_out = ([f"left out {len(seen)} holdout group{'s' if len(seen) != 1 else ''} seen "
                 "before: " + "; ".join(f"{g} ({x})" for g, x in seen.items())] if seen else [])
    plan = plan.model_copy(update={
        "screen_run": screen_run, "finalists": list(finalists),
        "acceptance": w.acceptance.model_dump(), "request_hash": _hash(w.request),
        "exposed": seen, "warnings": [*plan.warnings, *left_out]})
    spent = holdout_spent(project, w, plan)
    return plan.model_copy(update={
        "holdout_spent": spent,
        "warnings": [*plan.warnings, *(f"holdout spent: {s}" for s in spent)]})
