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


def _investigated(project: Project, runs: dict, screen_run: str, f: Finalist) -> str:
    """The investigation run that tested this change on this deployment, from this screen.
    Only development evidence may motivate a change verified on the holdout."""
    from observatory.investigations.plan import ACTIONABLE, TESTS, parse
    test, _ = parse(f.variant or "")
    if test not in TESTS:
        raise PlanError(f"no change '{f.variant}'; verifiable changes: "
                        + ", ".join(ACTIONABLE) + " (retrieval as retrieval:FIELD)")
    if test not in ACTIONABLE:
        raise PlanError(f"{f.variant} is diagnostic: it changes the input to test a "
                        "hypothesis, not something the app can do. Verifiable changes: "
                        + ", ".join(ACTIONABLE))
    for r in sorted(runs.values(), key=lambda r: r.created_at, reverse=True):
        if r.kind != "investigate" or r.plan_id is None:
            continue
        path = project.root / "plans" / f"{r.plan_id}.yaml"
        inv = load_plan(path).investigation if path.exists() else None
        if (inv is not None and inv.source_run == screen_run
                and inv.deployment == f.deployment_id
                and any(a.intervention == f.variant for a in inv.arms)):
            return r.id
    field = f" --field {f.variant.split(':', 1)[1]}" if test == "retrieval" else ""
    raise PlanError(f"no investigation of {f.variant} on {f.deployment_id} from run "
                    f"{screen_run}. Test the change on dev cases first: observatory "
                    f"investigate --run {screen_run} --test {test}{field} --deployment "
                    f"{f.deployment_id}")


def _with_variants(project: Project, plan: Plan, screen_run: str, finalists: list[Finalist],
                   evidence: dict[str, str]) -> Plan:
    """The finalists with a change run it on every holdout case; everyone else unchanged."""
    from observatory.investigations.plan import arm_changes, priced
    from observatory.plan import Arm, Investigation
    changed = [f for f in finalists if f.variant is not None]
    if len(changed) > 1:
        raise PlanError("verify one changed finalist at a time")
    f = changed[0]
    variant = f.variant or ""
    test, field = variant.partition(":")[0], (variant.partition(":")[2] or None)
    plain = [d.id for d in plan.deployments if d.id != f.deployment_id]
    arms = [Arm(intervention="none", case_ids=plan.case_ids, deployment_ids=plain),
            Arm(intervention=variant, case_ids=plan.case_ids,
                deployment_ids=[f.deployment_id])]
    inv = Investigation(test=test, source_run=screen_run, deployment=f.deployment_id,
                        field=field, arms=arms, what={}, evidence_run=evidence[f.deployment_id])
    plan = plan.model_copy(update={"investigation": inv})
    built = arm_changes(project, plan)
    what = {variant: {cid: ch.what for (iv, cid), ch in built.items()}}
    untouched = [cid for cid in plan.case_ids if (variant, cid) not in built]
    plan = plan.model_copy(update={"investigation": inv.model_copy(update={"what": what})})
    if untouched:
        plan = plan.model_copy(update={"warnings": [
            *plan.warnings, f"{variant} does not change {len(untouched)} holdout case"
            f"{'s' * (len(untouched) != 1)} ({', '.join(untouched)}): sent as they are"]})
    return priced(project, plan)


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
    evidence: dict[str, str] = {}
    for f in finalists:
        if f.variant is not None:
            evidence[f.deployment_id] = _investigated(project, runs, screen_run, f)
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
    if evidence:
        plan = _with_variants(project, plan, screen_run, finalists, evidence)
    spent = holdout_spent(project, w, plan)
    return plan.model_copy(update={
        "holdout_spent": spent,
        "warnings": [*plan.warnings, *(f"holdout spent: {s}" for s in spent)]})
