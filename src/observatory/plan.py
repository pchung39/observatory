"""A plan freezes what a run will do, so the developer approves exactly that (SPEC §6).

It records the cases (with a fingerprint of each rendered prompt), the deployments
(with a fingerprint of their settings), the workload template, repeats, output cap
and budget, plus cost estimates and where data will go. `verify_plan` refuses a
plan whose inputs changed after it was made.
"""

import hashlib
import json
import secrets
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

import yaml
from pydantic import BaseModel, ConfigDict, Field

from observatory.contracts import ContractError, Deployment, Project, Workload
from observatory.runner.estimate import estimate
from observatory.runner.render import case_hash, render

OFFLINE = "offline: nothing leaves this machine"
Split = Literal["dev", "holdout", "all"]


class PlanError(Exception):
    """The plan cannot be made, or no longer matches the project."""


def _hash(model: BaseModel) -> str:
    return hashlib.sha256(model.model_dump_json().encode()).hexdigest()


def _settings_hash(d: Deployment) -> str:
    """Everything that can change a result. The display name cannot, so it is left out."""
    return hashlib.sha256(d.model_dump_json(exclude={"name"}).encode()).hexdigest()


class Finalist(BaseModel):
    """A deployment to verify, as it is or with an investigated change (`variant`, e.g.
    schema_mode or retrieval:service)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    deployment_id: str
    variant: str | None = None


class Arm(BaseModel):
    """One side of an investigation: "none" is the unchanged baseline."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    intervention: str
    case_ids: list[str]
    deployment_ids: list[str] | None = None  # None: every deployment in the plan


class Investigation(BaseModel):
    """What an investigation changes, frozen in its plan (M4)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    test: str
    source_run: str
    deployment: str
    field: str | None = None  # retrieval: the request field records are filtered on
    arms: list[Arm]
    what: dict[str, dict[str, str]]  # intervention -> case -> exactly what changed
    not_applicable: dict[str, str] = Field(default_factory=dict)  # case -> why not
    target_dropped: dict[str, list[str]] = Field(default_factory=dict)  # intervention -> cases
    evidence_run: str | None = None  # verify: the investigation run that motivated the change


class PlanDeployment(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    provider: str
    model: str
    destination: str
    requests: int
    typical_usd: float
    ceiling_usd: float
    settings_hash: str


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Literal[1] = 1
    id: str
    created_at: str
    workload: str
    split: Split
    repeats: int
    max_output_tokens: int
    budget_usd: float | None
    case_ids: list[str]
    case_hashes: dict[str, str]
    workload_hash: str
    deployments: list[PlanDeployment]
    files_sent: list[str]  # file inputs whose contents go into prompts
    warnings: list[str]
    kind: Literal["screen", "probe", "verify", "investigate"] = "screen"
    investigation: Investigation | None = None
    # verify only: what it verifies and the bar it is judged against, frozen here
    screen_run: str | None = None
    finalists: list[Finalist] = []
    acceptance: dict | None = None
    request_hash: str | None = None
    holdout_spent: list[str] = []  # why earlier holdout results may have shaped this run
    exposed: dict[str, str] = Field(default_factory=dict)  # holdout group -> where seen

    @property
    def requests(self) -> int:
        return sum(d.requests for d in self.deployments)

    @property
    def typical_usd(self) -> float:
        return sum(d.typical_usd for d in self.deployments)

    @property
    def ceiling_usd(self) -> float:
        return sum(d.ceiling_usd for d in self.deployments)

    @property
    def remote(self) -> list[PlanDeployment]:
        return [d for d in self.deployments if d.destination != OFFLINE]


def _destination(d: Deployment) -> str:
    if d.provider == "offline":
        return OFFLINE
    return urlparse(d.base_url or "").hostname or (d.base_url or "unknown")


def _cases(project: Project, workload_id: str, split: Split):
    return [c for c in project.cases[workload_id].cases
            if c.confirmed and (split == "all" or c.split == split)]


def build_plan(project: Project, workload_id: str, *, split: Split = "dev",
               deployment_ids: list[str] | None = None, repeats: int = 1,
               max_output_tokens: int = 512, budget_usd: float | None = None,
               case_ids: list[str] | None = None,
               kind: Literal["screen", "probe", "verify", "investigate"] = "screen") -> Plan:
    workload: Workload = project.workload(workload_id)
    if workload_id not in project.cases:
        raise PlanError(f"no cases file for {workload_id}")
    cases = _cases(project, workload_id, split)
    if case_ids is not None:
        cases = [c for c in cases if c.id in case_ids]
    if not cases:
        raise PlanError(f"no confirmed {split} cases for {workload_id}")
    from observatory.cases.confirm import changed
    edited = changed(project, workload_id, cases)
    if edited:
        raise PlanError(f"{', '.join(edited)} changed after it was confirmed; check it again "
                        f"with observatory cases confirm {workload_id} {' '.join(edited)}")
    known = {d.id: d for d in project.deployments}
    missing = [i for i in deployment_ids or [] if i not in known]
    if missing:
        raise PlanError(f"no deployment {', '.join(missing)}")
    deployments = [known[i] for i in deployment_ids] if deployment_ids else project.deployments
    unpriced = [d.id for d in deployments if d.provider != "offline" and d.price is None]
    if unpriced:
        raise PlanError(f"{', '.join(unpriced)} has no price: add one with its source, "
                        "or the budget cannot be enforced")
    if repeats < 1:
        raise PlanError("repeats must be at least 1")
    remote = [d for d in deployments if d.provider != "offline"]
    if remote and budget_usd is None:
        raise PlanError("set a budget (--budget-usd) before sending cases to a provider")

    planned: list[PlanDeployment] = []
    for d in deployments:
        typical = ceiling = 0.0
        for c in cases:
            request, _ = render(workload, c, d, project.repo, max_tokens=max_output_tokens)
            e = estimate(request, d)
            typical += (e.typical_usd or 0.0) * repeats
            ceiling += (e.ceiling_usd or 0.0) * repeats
        planned.append(PlanDeployment(
            id=d.id, provider=d.provider, model=d.model, destination=_destination(d),
            requests=len(cases) * repeats, typical_usd=typical, ceiling_usd=ceiling,
            settings_hash=_settings_hash(d)))

    warnings = []
    seen = sorted({c.group for c in cases if c.split == "holdout"})
    if kind != "verify" and seen:
        warnings.append(f"this sends holdout cases: group{'s' if len(seen) > 1 else ''} "
                        f"{', '.join(seen)} cannot be used to verify afterwards")
    total_ceiling = sum(p.ceiling_usd for p in planned)
    if budget_usd is not None and total_ceiling > budget_usd:
        warnings.append(f"the budget (${budget_usd:.4f}) is below the worst-case ceiling "
                        f"(${total_ceiling:.4f}); the run may pause before it finishes")
    return Plan(
        id=datetime.now(UTC).strftime("p-%Y%m%d-%H%M%S-") + secrets.token_hex(2),
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        workload=workload_id, split=split, repeats=repeats,
        max_output_tokens=max_output_tokens, budget_usd=budget_usd,
        case_ids=[c.id for c in cases],
        case_hashes={c.id: case_hash(workload, c, project.repo) for c in cases},
        workload_hash=_hash(workload), deployments=planned, kind=kind,
        files_sent=sorted({f for c in cases for f in c.files.values()}),
        warnings=warnings,
    )


def write_plan(project: Project, plan: Plan) -> Path:
    path = project.root / "plans" / f"{plan.id}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(plan.model_dump_json())
    path.write_text("# Frozen run plan. Edit the project files and make a new plan instead.\n"
                    + yaml.safe_dump(data, sort_keys=False, width=100))
    return path


def load_plan(path: Path) -> Plan:
    try:
        return Plan.model_validate(yaml.safe_load(path.read_text()))
    except FileNotFoundError as e:
        raise PlanError(f"no plan at {path}") from e


def verify_plan(project: Project, plan: Plan) -> list[str]:
    """Everything that changed since the plan was made. Empty means safe to run."""
    problems: list[str] = []
    try:
        workload = project.workload(plan.workload)
    except ContractError:
        return [f"workload {plan.workload} no longer exists"]
    if _hash(workload) != plan.workload_hash:
        problems.append(f"workload {plan.workload} changed since the plan")
    deployments = {d.id: d for d in project.deployments}
    for pd in plan.deployments:
        d = deployments.get(pd.id)
        if d is None:
            problems.append(f"deployment {pd.id} no longer exists")
        elif _settings_hash(d) != pd.settings_hash:
            problems.append(f"deployment {pd.id} changed since the plan")
    case_file = project.cases.get(plan.workload)
    cases = {c.id: c for c in case_file.cases} if case_file else {}
    for cid in plan.case_ids:
        c = cases.get(cid)
        if c is None:
            problems.append(f"case {cid} no longer exists")
        elif not c.confirmed:
            problems.append(f"case {cid} is no longer confirmed")
        elif case_hash(workload, c, project.repo) != plan.case_hashes.get(cid):
            problems.append(f"case {cid} changed since the plan")
    return problems


SAMPLE_CHARS = 160


def sample_payload(plan: Plan, project: Project) -> tuple[str, str, list[tuple[str, str]]] | None:
    """The first case's messages as the first remote deployment would receive them, each cut
    to SAMPLE_CHARS with newlines shown as \\n. Headers and keys are never part of it.
    None when nothing leaves the machine."""
    if not plan.remote:
        return None
    d = plan.remote[0]
    dep = next(x for x in project.deployments if x.id == d.id)
    case = next(c for c in project.cases[plan.workload].cases if c.id == plan.case_ids[0])
    request, _ = render(project.workload(plan.workload), case, dep, project.repo,
                        max_tokens=plan.max_output_tokens)
    messages = []
    for m in request.messages:
        text = m["content"].replace("\n", "\\n")
        messages.append((m["role"], text[:SAMPLE_CHARS] + ("…" if len(text) > SAMPLE_CHARS
                                                           else "")))
    return d.id, case.id, messages


def describe(plan: Plan, project: Project) -> str:
    """The text a developer reads before approving."""
    what = {"probe": "probe", "verify": f"verify · {plan.split} split"}.get(
        plan.kind, f"{plan.split} split")
    out = [f"Plan {plan.id} · {plan.workload} · {what} · "
           f"{len(plan.case_ids)} cases × {plan.repeats} repeat{'s' * (plan.repeats > 1)}"
           f" · output cap {plan.max_output_tokens} tokens", ""]
    by_id = {x.id: x for x in project.deployments}
    names = {d.id: by_id[d.id].display_name if d.id in by_id else d.id for d in plan.deployments}
    w = max([12, *(len(n) for n in names.values())])
    for d in plan.deployments:
        out.append(f"  {names[d.id]:<{w}} {d.destination:<40} {d.requests:>4} requests   "
                   f"typical ${d.typical_usd:.4f}   ceiling ${d.ceiling_usd:.4f}")
    budget = "none" if plan.budget_usd is None else f"${plan.budget_usd:.2f}"
    out += ["", f"Total: {plan.requests} requests · typical ${plan.typical_usd:.4f} · "
                f"ceiling ${plan.ceiling_usd:.4f} · budget {budget}"]
    if plan.remote:
        hosts = ", ".join(sorted({d.destination for d in plan.remote}))
        out += ["", f"Leaves this machine, to {hosts}: each case's prompt"
                + (", including the full contents of:" if plan.files_sent else ".")]
        out += [f"  {f}" for f in plan.files_sent]
        sample = sample_payload(plan, project)
        assert sample is not None
        dep_id, case_id, messages = sample
        out += ["", f"Sample payload ({names[dep_id]}, {case_id}):"]
        out += [f"  {role}: {content}" for role, content in messages]
    inv = plan.investigation
    if inv is not None:
        out += ["", f"Investigation: {inv.test}" + (f" on {inv.field}" if inv.field else "")
                + f" · {names.get(inv.deployment, inv.deployment)} · from screen run "
                f"{inv.source_run}",
                "  Each case runs unchanged and changed, in the same run:"]
        for arm in inv.arms:
            if arm.intervention != "none":
                out.append(f"  {arm.intervention}: {len(arm.case_ids)} cases")
        first = next(a for a in inv.arms if a.intervention != "none")
        cid = first.case_ids[0]
        out.append(f"  e.g. {cid}: {inv.what[first.intervention][cid]}")
        if inv.not_applicable:
            out.append(f"  Not changed, not sent: {len(inv.not_applicable)} cases "
                       f"({', '.join(inv.not_applicable)})")
    for w in plan.warnings:
        out += ["", f"Warning: {w}"]
    return "\n".join(out) + "\n"
