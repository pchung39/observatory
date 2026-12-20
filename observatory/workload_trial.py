"""Load the capture-first trial.yaml (SPEC §8) for the workload stage.

This is the new trial shape: `workload`, `areas`, `bar`, `stages`, `setups`,
`settings`. Later stages (`stages`, `settings`) are accepted and kept but not
used yet. The old hand-written-cases trial (trial.Trial) is separate and is
retired once turn replay ships.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from observatory.areas import AreasConfig
from observatory.importers.claude_code import parse_since
from observatory.trial import Bar, Price, TrialError
from observatory.workload import Buckets, WorkloadConfig


class WorkloadSection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Literal["captures", "import:claude-code", "proxy"] = "captures"
    since: str = "14d"
    buckets: Buckets = Buckets()
    cross_cutting_share: float = Field(default=0.6, gt=0, le=1)
    sample: dict[str, Any] | None = None  # used by the parity stage (v0.2)

    @field_validator("since")
    @classmethod
    def _valid_since(cls, v: str) -> str:
        parse_since(v)  # raises ValueError with a clear message
        return v


class WorkloadSetup(BaseModel):
    """A setup as the workload stage sees it: who it is and what it costs.

    Fields for later stages (api_key_env, params, transforms, first, fallback)
    are accepted and ignored here.
    """

    model_config = ConfigDict(extra="allow")
    id: str
    kind: Literal["single", "cascade"] = "single"
    api: Literal["openai", "anthropic"] | None = None
    base_url: str | None = None
    model: str | None = None
    price: Price | None = None


class WorkloadTrial(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    workload: WorkloadSection = WorkloadSection()
    areas: AreasConfig = AreasConfig()
    bar: Bar | None = None
    stages: dict[str, Any] = {}
    setups: list[WorkloadSetup] = Field(min_length=1)
    baseline: str | None = None
    settings: dict[str, Any] = {}
    source_dir: Path = Path(".")

    @property
    def baseline_id(self) -> str:
        if self.baseline:
            return self.baseline
        ids = [s.id for s in self.setups]
        return "baseline" if "baseline" in ids else ids[0]

    @property
    def baseline_setup(self) -> WorkloadSetup:
        return next(s for s in self.setups if s.id == self.baseline_id)

    @property
    def baseline_price(self) -> Price:
        price = self.baseline_setup.price
        assert price is not None  # checked at load time
        return price

    @property
    def repo_root(self) -> Path:
        return (self.source_dir / self.areas.root).resolve()

    def _candidates(self) -> list[WorkloadSetup]:
        return [s for s in self.setups if s.id != self.baseline_id and s.kind == "single"]

    def candidate_prices(self) -> dict[str, Price]:
        return {s.id: s.price for s in self._candidates() if s.price is not None}

    def unpriced_candidates(self) -> list[str]:
        return [s.id for s in self._candidates() if s.price is None]

    def workload_config(self) -> WorkloadConfig:
        return WorkloadConfig(
            buckets=self.workload.buckets,
            cross_cutting_share=self.workload.cross_cutting_share,
            min_sessions=self.areas.min_evidence.sessions,
        )


def load_workload_trial(path: str | Path) -> WorkloadTrial:
    path = Path(path)
    try:
        raw = yaml.safe_load(path.read_text()) or {}
    except yaml.YAMLError as e:
        raise TrialError(f"{path}: not valid YAML: {e}") from e
    if not isinstance(raw, dict):
        raise TrialError(f"{path}: expected a mapping at the top level")
    try:
        trial = WorkloadTrial.model_validate({**raw, "source_dir": path.parent})
    except ValidationError as e:
        problems = "\n  ".join(
            f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors()
        )
        raise TrialError(f"{path}:\n  {problems}") from e

    ids = [s.id for s in trial.setups]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise TrialError(f"{path}: duplicate setup ids: {', '.join(dupes)}")
    if trial.baseline and trial.baseline not in ids:
        raise TrialError(f"{path}: baseline {trial.baseline!r} is not a setup id ({ids})")
    if trial.baseline_setup.price is None:
        raise TrialError(
            f"{path}: baseline {trial.baseline_id!r} needs a price to compute spend "
            "(USD per million tokens, including cache_read_per_mtok and cache_write_per_mtok)"
        )
    return trial
