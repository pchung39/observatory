"""Probes: cheap real calls that check what a pinned endpoint actually does.

A probe is a tiny run of the workload's shortest and longest confirmed cases, through the
same plan, approval, budget, raw logs and retries as any run. Fixed checks on top:
1. the call succeeded with the pinned settings
2. the pinned host served it
3. the answer is strict JSON that matches the case schema (when JSON is needed)
4. no reasoning tokens came back when reasoning was turned off
Answers are not graded for correctness here; screening does that.

Results become measured facts in .observatory/catalog/measured.yaml.
"""

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime

import yaml
from jsonschema import Draft202012Validator

from observatory.contracts import Deployment, JsonSchemaCheck, Project, Trial
from observatory.contracts.catalog import OverridesFile, Patch, Source, Target
from observatory.plan import Plan, build_plan
from observatory.runner.render import messages_for
from observatory.runner.run import (
    RETRYABLE,
    ProviderFactory,
    latest_attempts,
    run_plan,
)
from observatory.runner.store import Store

UNSETTLED = RETRYABLE | {"uncertain", "interrupted", "unavailable"}


@dataclass
class ProbeResult:
    deployment_id: str
    ok: bool | None  # None: could not probe (rate limit, network); not a verdict
    problems: list[str] = field(default_factory=list)
    schema_checked: bool = False


def probe_cases(project: Project, workload_id: str) -> list[str]:
    """The shortest and the longest confirmed dev case, by rendered prompt length.

    Never a holdout case: a probe that saw one would spend its group.
    """
    w = project.workload(workload_id)
    cases = [c for c in project.cases[workload_id].cases if c.confirmed and c.split == "dev"]
    sized = sorted(cases, key=lambda c: (sum(len(m["content"])
                                             for m in messages_for(w, c, project.repo)), c.id))
    return list(dict.fromkeys([sized[0].id, sized[-1].id])) if sized else []


def probe_plan(project: Project, workload_id: str, deployment_ids: list[str], *,
               budget_usd: float | None, max_output_tokens: int = 512) -> Plan:
    return build_plan(project, workload_id, split="all", deployment_ids=deployment_ids,
                      max_output_tokens=max_output_tokens, budget_usd=budget_usd,
                      case_ids=probe_cases(project, workload_id), kind="probe")


def case_schema(project: Project, workload_id: str) -> dict | None:
    for c in project.cases[workload_id].cases:
        for check in c.expect:
            if isinstance(check, JsonSchemaCheck):
                return check.json_schema
    return None


def _check(t: Trial, d: Deployment, needs_json: bool, schema: dict | None) -> tuple[
        bool | None, list[str]]:
    if t.status == "error":
        if t.error_kind in UNSETTLED:
            return None, [f"could not probe: {t.error}"]
        return False, [f"the host refused the pinned settings: {t.error}"]
    problems = []
    if d.host and t.served_provider and t.served_provider != d.host:
        problems.append(f"served by {t.served_provider}, not the pinned {d.host}")
    if needs_json:
        text = (t.output_text or "").strip()
        try:
            answer = json.loads(text)
            valid = isinstance(answer, dict) and (
                schema is None or not list(Draft202012Validator(schema).iter_errors(answer)))
        except json.JSONDecodeError:
            valid = False
        if not valid:
            problems.append(f"schema-enforced JSON not honoured: {text[:60]!r}")
    if (d.params.get("reasoning") or {}).get("effort") == "none" and t.reasoning_tokens:
        problems.append(f"{t.reasoning_tokens} reasoning tokens with reasoning turned off")
    return (not problems), problems


def probe_results(project: Project, run_id: str) -> dict[str, ProbeResult]:
    store = Store(project.root / "runs" / "observatory.db")
    try:
        run = store.get_run(run_id)
        latest = latest_attempts(store.trials(run_id))
    finally:
        store.close()
    w = project.workload(run.workload_id)
    schema = case_schema(project, run.workload_id)
    needs_json = w.required.json_output or schema is not None
    deployments = {d.id: d for d in project.deployments}
    out: dict[str, ProbeResult] = {}
    for dep_id in run.deployment_ids:
        d = deployments.get(dep_id)
        if d is None:
            continue
        verdicts, problems = [], []
        for t in latest.values():
            if t.deployment_id != dep_id or t.status == "sent":
                continue
            ok, found = _check(t, d, needs_json, schema)
            verdicts.append(ok)
            problems += [p for p in found if p not in problems]
        if not verdicts:
            out[dep_id] = ProbeResult(dep_id, None, ["could not probe: no calls finished"])
            continue
        ok = False if False in verdicts else (None if None in verdicts else True)
        checked = needs_json and "response_format" in d.params
        out[dep_id] = ProbeResult(dep_id, ok, problems if ok is not True else [], checked)
    return out


def record_measured(project: Project, run_id: str) -> list[Patch]:
    """Write what the probes settled as measured facts."""
    deployments = {d.id: d for d in project.deployments}
    patches = []
    at = datetime.now(UTC)
    for dep_id, r in probe_results(project, run_id).items():
        d = deployments[dep_id]
        order = ((d.params.get("provider") or {}).get("order") or [None])[0]
        if r.ok is None or not r.schema_checked or not order:
            continue
        schema_ok = not any("schema-enforced JSON" in p for p in r.problems)
        model, _, variant = d.model.partition(":")
        patches.append(Patch(
            target=Target(model=model, tag=order, variant=variant or None),
            field="structured_outputs", value=schema_ok,
            source=Source(kind="measured", run_id=run_id, at=at,
                          note="probe: strict JSON with the case schema")))
    if patches:
        path = project.root / "catalog" / "measured.yaml"
        existing = (OverridesFile.model_validate(yaml.safe_load(path.read_text())).patches
                    if path.exists() else [])
        data = OverridesFile(version=1, patches=[*existing, *patches])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(data.model_dump(mode="json"), sort_keys=False))
    return patches


def run_probes(project: Project, workload_id: str, deployment_ids: list[str], *,
               budget_usd: float | None, run_id: str | None = None,
               provider_factory: ProviderFactory | None = None,
               sleep=None, max_output_tokens: int = 512) -> str:
    """Plan, run and record probes without asking. Callers that send data must ask first."""
    plan = probe_plan(project, workload_id, deployment_ids, budget_usd=budget_usd,
                      max_output_tokens=max_output_tokens)
    kwargs = {"sleep": sleep} if sleep is not None else {}
    rid = run_plan(project, plan, run_id=run_id, provider_factory=provider_factory, **kwargs)
    record_measured(project, rid)
    return rid


def ruled_out(project: Project) -> dict[str, list[str]]:
    """Deployments whose latest probe failed, with why."""
    db = project.root / "runs" / "observatory.db"
    if not db.exists():
        return {}
    store = Store(db)
    try:
        probes = [r for r in store.list_runs() if r.kind == "probe"]
    finally:
        store.close()
    out: dict[str, list[str]] = {}
    for run in probes:  # oldest first: the latest probe of each deployment wins
        for dep_id, r in probe_results(project, run.id).items():
            if r.ok is False:
                out[dep_id] = r.problems
            elif r.ok is True:
                out.pop(dep_id, None)
    return out

