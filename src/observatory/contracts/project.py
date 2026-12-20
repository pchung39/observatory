"""Load and cross-check everything under .observatory/."""

from dataclasses import dataclass
from pathlib import Path
from typing import TypeVar

import yaml
from pydantic import BaseModel, ValidationError

from .case import CaseFile
from .deployment import Deployment, DeploymentsFile
from .workload import Workload, WorkloadsFile


class ContractError(Exception):
    """A project file is missing, invalid, or inconsistent with the others."""


@dataclass(frozen=True)
class Project:
    root: Path  # the .observatory/ directory
    workloads: list[Workload]
    deployments: list[Deployment]
    cases: dict[str, CaseFile]  # by workload id

    @property
    def repo(self) -> Path:
        """The developer's repository: file inputs are relative to it."""
        return self.root.parent

    @property
    def incumbent(self) -> Deployment:
        return next(d for d in self.deployments if d.role == "incumbent")

    def workload(self, workload_id: str) -> Workload:
        for w in self.workloads:
            if w.id == workload_id:
                return w
        raise ContractError(f"no workload {workload_id!r}")


def _read(path: Path) -> object:
    try:
        return yaml.safe_load(path.read_text())
    except FileNotFoundError as e:
        raise ContractError(f"missing file: {path}") from e
    except yaml.YAMLError as e:
        raise ContractError(f"{path}: not valid YAML: {e}") from e


M = TypeVar("M", bound=BaseModel)


def _parse(model: type[M], path: Path) -> M:
    try:
        return model.model_validate(_read(path))
    except ValidationError as e:
        raise ContractError(f"{path}:\n{e}") from e


def load_project(root: Path) -> Project:
    workloads = _parse(WorkloadsFile, root / "workloads.yaml").workloads
    deployments = _parse(DeploymentsFile, root / "deployments.yaml").deployments

    for kind, ids in (("workload", [w.id for w in workloads]),
                      ("deployment", [d.id for d in deployments])):
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        if dupes:
            raise ContractError(f"duplicate {kind} id: {', '.join(dupes)}")
    incumbents = [d.id for d in deployments if d.role == "incumbent"]
    if len(incumbents) != 1:
        raise ContractError(f"need exactly one incumbent deployment, found {len(incumbents)}")

    known = {w.id for w in workloads}
    cases: dict[str, CaseFile] = {}
    for path in sorted((root / "cases").glob("*.yaml")):
        cf = _parse(CaseFile, path)
        if cf.workload not in known:
            raise ContractError(f"{path}: workload {cf.workload!r} is not in workloads.yaml")
        if cf.workload in cases:
            raise ContractError(f"{path}: a second cases file for {cf.workload!r}")
        cases[cf.workload] = cf
    candidates = {d.id for d in deployments if d.role == "candidate"}
    for w in workloads:
        inputs = {k for c in (cases[w.id].cases if w.id in cases else [])
                  for k in (*c.input, *c.files)}
        for r in w.hybrid:
            if r.send_to not in candidates:
                raise ContractError(f"workload {w.id}: route {r.name!r} sends to "
                                    f"{r.send_to!r}, which is not a candidate deployment")
            unknown = sorted(set(r.when) - inputs)
            if unknown:
                raise ContractError(
                    f"workload {w.id}: route {r.name!r} uses {', '.join(unknown)}, which is "
                    "not a request input of its cases (routing may use only what the app "
                    "has before the answer)")
    return Project(root=root, workloads=workloads, deployments=deployments, cases=cases)
