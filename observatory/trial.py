"""Load and validate trial.yaml and its cases.jsonl."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    ValidationError,
    field_validator,
)


class TrialError(ValueError):
    """A trial or its cases failed validation. The message lists every problem."""


class Bar(BaseModel):
    model_config = ConfigDict(extra="forbid")
    parity_margin: float = Field(ge=0, le=1)
    cost_per_task_max: float = Field(gt=0)
    wall_clock_max: float = Field(gt=0)


class Price(BaseModel):
    """USD per million tokens. Missing cache rates fall back to the input rate."""

    model_config = ConfigDict(extra="forbid")
    input_per_mtok: float = Field(ge=0)
    output_per_mtok: float = Field(ge=0)
    cache_read_per_mtok: float | None = Field(default=None, ge=0)
    cache_write_per_mtok: float | None = Field(default=None, ge=0)


RESERVED_PARAMS = {"model", "messages", "system", "stream", "stream_options", "max_tokens",
                   "tools"}


class Setup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    api: Literal["openai", "anthropic"]
    base_url: str
    model: str
    api_key_env: str | None = None  # name of the env var holding the key, never the key
    # Extra request-body fields sent as-is, e.g. {output_config: {effort: low}}.
    params: dict[str, Any] = {}
    price: Price | None = None  # None = cost unknown (shown as "-"), not free

    @field_validator("params")
    @classmethod
    def _no_core_overrides(cls, v: dict[str, Any]) -> dict[str, Any]:
        clash = sorted(set(v) & RESERVED_PARAMS)
        if clash:
            raise ValueError(f"params may not set {', '.join(clash)}; Observatory controls them")
        return v


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    warmups: int = Field(default=1, ge=0)
    repeats: int = Field(default=1, ge=1)
    max_tokens: int = Field(default=512, ge=1)
    timeout_s: float = Field(default=120.0, gt=0)
    seed: int | None = None  # order shuffle seed; picked and recorded when not given


class Case(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    prompt: str
    expect: str
    context: list[dict[str, Any]] | None = None
    tools: list[dict[str, Any]] | None = None
    note: str | None = None


class Trial(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    kind: Literal["request"]
    cases_file: str = Field(alias="cases")
    bar: Bar
    setups: list[Setup] = Field(min_length=1)
    baseline: str | None = None  # setup id of your current setup; see baseline_id
    settings: Settings = Settings()
    source_dir: Path = Path(".")
    _cases: list[Case] = PrivateAttr(default_factory=list)

    @property
    def cases(self) -> list[Case]:
        return self._cases

    @property
    def baseline_id(self) -> str:
        """Explicit `baseline:`, else a setup named 'baseline', else the first setup."""
        if self.baseline:
            return self.baseline
        ids = [s.id for s in self.setups]
        return "baseline" if "baseline" in ids else ids[0]


def load_cases(path: Path) -> list[Case]:
    """Parse cases.jsonl. Collect every bad row, then raise once with all of them."""
    cases: list[Case] = []
    errors: list[str] = []
    seen: set[str] = set()
    for lineno, line in enumerate(path.read_text().splitlines(), start=1):
        if not line.strip():
            continue
        try:
            case = Case.model_validate(json.loads(line))
        except json.JSONDecodeError as e:
            errors.append(f"line {lineno}: not valid JSON ({e.msg})")
            continue
        except ValidationError as e:
            fields = ", ".join(".".join(map(str, err["loc"])) or "row" for err in e.errors())
            errors.append(f"line {lineno}: invalid fields: {fields}")
            continue
        if case.id in seen:
            errors.append(f"line {lineno}: duplicate case id {case.id!r}")
            continue
        seen.add(case.id)
        cases.append(case)
    if errors:
        raise TrialError(f"{path}:\n  " + "\n  ".join(errors))
    return cases


def load_trial(path: str | Path) -> Trial:
    path = Path(path)
    try:
        raw = yaml.safe_load(path.read_text())
    except yaml.YAMLError as e:
        raise TrialError(f"{path}: not valid YAML: {e}") from e
    try:
        trial = Trial.model_validate({**raw, "source_dir": path.parent})
    except ValidationError as e:
        problems = "\n  ".join(
            f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors()
        )
        raise TrialError(f"{path}:\n  {problems}") from e
    ids = [s.id for s in trial.setups]
    if len(ids) != len(set(ids)):
        raise TrialError(f"{path}: setup ids must be unique, got {ids}")
    if trial.baseline and trial.baseline not in ids:
        raise TrialError(f"{path}: baseline {trial.baseline!r} is not a setup id ({ids})")
    trial._cases = load_cases(path.parent / trial.cases_file)
    return trial
