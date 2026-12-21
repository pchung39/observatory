"""Is the project valid, and is each workload ready to screen or verify? (M6.4) Read-only.

The skill drafts `.observatory/` files; this says whether the engine will accept them and what
is missing, using the engine's own rules: the strict contracts, confirmed cases only, cases
changed since confirmation, file inputs on disk, priced deployments, the acceptance bar and
holdout groups not yet seen.
"""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from observatory.cases.confirm import status
from observatory.cases.review import review
from observatory.contracts import ContractError, Project, load_project
from observatory.decisions.stats import cases_needed_zero
from observatory.decisions.verify import exposure

VERSION = "1"
SCREEN = ("cases", "confirmed dev cases", "changed since confirmed", "file inputs",
          "current model", "candidates")
VERIFY = (*SCREEN, "acceptance", "holdout groups")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Item(_Model):
    name: str
    state: Literal["ok", "missing", "warn"]
    detail: str


class WorkloadCheck(_Model):
    workload: str
    screen_ready: bool
    verify_ready: bool
    items: list[Item]
    next: list[str]


class Check(_Model):
    version: Literal["1"] = VERSION
    project: str
    valid: bool
    errors: list[str] = Field(default_factory=list)
    workloads: list[WorkloadCheck] = Field(default_factory=list)


def root_of(path: Path) -> Path:
    return path if path.name == ".observatory" else path / ".observatory"


def check(path: Path) -> Check:
    root = root_of(path)
    if not root.is_dir():
        return Check(project=str(root), valid=False,
                     errors=[f"no .observatory directory at {root}: draft the project files "
                             "first (workloads.yaml, deployments.yaml, cases/)"])
    try:
        project = load_project(root)
    except ContractError as e:
        return Check(project=str(root), valid=False, errors=[str(e)])
    return Check(project=str(root), valid=True,
                 workloads=[workload_check(project, w.id) for w in project.workloads])


def workload_check(project: Project, workload_id: str) -> WorkloadCheck:
    w = project.workload(workload_id)
    cases = project.cases[workload_id].cases if workload_id in project.cases else []
    st = status(project, workload_id)
    items: list[Item] = []
    nxt: list[str] = []

    if not cases:
        items.append(Item(name="cases", state="missing",
                          detail=f"no cases file: draft .observatory/cases/{workload_id}.yaml"))
    else:
        items.append(Item(name="cases", state="ok", detail=f"{len(cases)} cases"))
    usable = [c for c in cases if c.confirmed and st.get(c.id) != "changed"]
    dev = [c for c in usable if c.split == "dev"]
    drafts = [c.id for c in cases if st.get(c.id) in ("draft", "changed")]
    dev_drafts = sum(c.split == "dev" and c.id in drafts for c in cases)
    items.append(Item(name="confirmed dev cases", state="ok" if dev else "missing",
                      detail=f"{len(dev)} confirmed" + (f", {dev_drafts} drafts waiting"
                                                        if dev_drafts else "")))
    if drafts:
        nxt.append(f"observatory cases confirm {workload_id} {' '.join(drafts)}  "
                   "(the developer runs this)")
    changed = [i for i, s in st.items() if s == "changed"]
    items.append(Item(name="changed since confirmed", state="missing" if changed else "ok",
                      detail=", ".join(changed) if changed else "none"))
    missing_files = sorted({rel for c in cases for rel in c.files.values()
                            if not (project.repo / rel).is_file()})
    items.append(Item(name="file inputs", state="missing" if missing_files else "ok",
                      detail=("not found: " + ", ".join(missing_files)) if missing_files
                      else "all present"))

    inc = project.incumbent
    unpriced = inc.provider != "offline" and inc.price is None
    items.append(Item(name="current model", state="missing" if unpriced else "ok",
                      detail=f"{inc.id}: {inc.model} via {inc.provider}"
                      + ("; no price: add one with its source so the budget can be enforced"
                         if unpriced else "")))
    if unpriced:
        nxt.append(f"add a price for {inc.id} to deployments.yaml, with its source and date")
    candidates = [d for d in project.deployments if d.role == "candidate"]
    bad = [d.id for d in candidates if d.provider != "offline" and d.price is None]
    if not candidates:
        items.append(Item(name="candidates", state="missing", detail="none yet"))
        nxt.append(f"observatory candidates --workload {workload_id}")
    else:
        items.append(Item(name="candidates", state="missing" if bad else "ok",
                          detail=", ".join(d.id for d in candidates)
                          + (f"; no price: {', '.join(bad)}" if bad else "")))

    a = w.acceptance
    items.append(Item(name="acceptance", state="ok" if a else "missing",
                      detail=(f"quality ≥ {a.min_quality:.0%}, loss ≤ {a.max_loss:.0%}, critical "
                              f"≤ {a.max_critical_rate:.0%}, goal {a.goal}") if a else
                      "not set: agree the bar with the developer before any holdout result"))
    holdout = {c.group for c in usable if c.split == "holdout"}
    seen = set(exposure(project, workload_id))
    unseen = holdout - seen
    items.append(Item(name="holdout groups", state="ok" if unseen else "missing",
                      detail=f"{len(unseen)} unseen (confirmed cases only)"
                      + (f", {len(holdout & seen)} already seen "
                                                        "in a screen or probe" if holdout & seen
                                                        else "")))
    if a is not None:
        need = cases_needed_zero(a.max_critical_rate, a.confidence)
        have = sum(c.split == "holdout" for c in usable)
        items.append(Item(
            name="critical-failure bound", state="ok" if have >= need else "warn",
            detail=f"showing critical failures under {a.max_critical_rate:.0%} needs at least "
                   f"{need} holdout cases with none failing; there are {have}"))

    for text in review(project, workload_id).warnings:
        if "not confirmed" in text or "changed after" in text:
            continue  # already an item above
        items.append(Item(name="evidence", state="warn", detail=text))

    by = {i.name: i for i in items}
    screen_ready = all(by[n].state == "ok" for n in SCREEN if n in by)
    verify_ready = screen_ready and all(by[n].state == "ok" for n in VERIFY if n in by)
    if screen_ready:
        nxt.append(f"observatory plan --workload {workload_id} --split dev --budget-usd <cap>  "
                   "(show the plan; the developer approves the cap)")
    if a is None:
        nxt.append("add acceptance to workloads.yaml, agreed with the developer, before "
                   "verifying")
    return WorkloadCheck(workload=workload_id, screen_ready=screen_ready,
                         verify_ready=verify_ready, items=items, next=nxt)
