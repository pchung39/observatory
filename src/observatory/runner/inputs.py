"""The inputs a run was made with, saved beside its raw files (M5.1).

A decision depends on more than the trials: the acceptance criteria, the routing rules, the
case labels, each deployment's settings and price, and the grader. Every run saves them to
runs/<run_id>/inputs.json when it starts, so a report printed later is judged by the same
inputs. A revised analysis against today's files is possible, but labelled as one.
"""

import json
from dataclasses import dataclass, replace
from typing import Any

from observatory import __version__
from observatory.contracts import CaseFile, Deployment, Project, Run, Workload
from observatory.grading.grade import GRADER_VERSION

FILE = "inputs.json"


def _path(project: Project, run_id: str):
    return project.root / "runs" / run_id / FILE


def save_inputs(project: Project, run: Run) -> None:
    """Write the run's inputs once; a resumed run keeps the first copy."""
    path = _path(project, run.id)
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "run_id": run.id,
        "observatory_version": __version__,
        "grader_version": GRADER_VERSION,
        "workload": project.workload(run.workload_id).model_dump(mode="json", by_alias=True),
        "cases": project.cases[run.workload_id].model_dump(mode="json", by_alias=True),
        "deployments": [d.model_dump(mode="json", by_alias=True) for d in project.deployments],
    }
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


@dataclass(frozen=True)
class Inputs:
    project: Project  # the project as the run saw it
    grader_version: str
    changes: list[str]  # how today's files differ from the run's inputs


def _changes(now: Project, then: Project, workload_id: str, grader: Any) -> list[str]:
    out: list[str] = []
    w_now, w_then = now.workload(workload_id), then.workload(workload_id)
    if w_now.acceptance != w_then.acceptance:
        out.append("the acceptance criteria changed")
    if w_now.hybrid != w_then.hybrid:
        out.append("the hybrid routing rules changed")
    rest = {"acceptance", "hybrid"}
    if w_now.model_dump(exclude=rest) != w_then.model_dump(exclude=rest):
        out.append("the workload (prompt or checks) changed")
    c_now = {c.id: c for c in now.cases[workload_id].cases}
    c_then = {c.id: c for c in then.cases[workload_id].cases}
    edited = sorted(i for i in c_then if i in c_now and c_now[i] != c_then[i])
    if edited:
        out.append(f"case labels or inputs changed: {', '.join(edited)}")
    gone = sorted(set(c_then) - set(c_now))
    if gone:
        out.append(f"cases removed since: {', '.join(gone)}")
    d_now = {d.id: d for d in now.deployments}
    for d in then.deployments:
        if d.id in d_now and d_now[d.id] != d:
            out.append(f"{d.id} changed (settings or price)")
    if grader != GRADER_VERSION:
        out.append(f"the grader is now version {GRADER_VERSION}; this run used {grader}")
    return out


def load_inputs(project: Project, run_id: str, workload_id: str) -> Inputs | None:
    """The project as this run saw it, or None for a run that predates saved inputs."""
    path = _path(project, run_id)
    if not path.exists():
        return None
    data = json.loads(path.read_text())
    w = Workload.model_validate(data["workload"])
    then = replace(
        project,
        workloads=[w if x.id == w.id else x for x in project.workloads],
        deployments=[Deployment.model_validate(d) for d in data["deployments"]],
        cases={**project.cases, workload_id: CaseFile.model_validate(data["cases"])})
    return Inputs(then, data["grader_version"],
                  _changes(project, then, workload_id, data["grader_version"]))
