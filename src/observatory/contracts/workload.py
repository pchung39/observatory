"""A workload: one kind of model call in the developer's app (SPEC §5)."""

from typing import Literal

from pydantic import Field

from ._base import Strict

TaskType = Literal["classification", "extraction", "retrieval_qa", "agentic"]


class RequestTemplate(Strict):
    """Shared parts of every request. `user` is filled from a case's input with {name}."""

    system: str | None = None
    user: str
    response_format: dict | None = None  # a JSON schema for native enforcement


class Required(Strict):
    """Capabilities a deployment must have to be eligible."""

    tools: bool = False
    json_output: bool = False
    min_context: int | None = None


class Traffic(Strict):
    calls_per_day: int | None = None
    peak_per_minute: int | None = None


class Constraints(Strict):
    """What a candidate endpoint must satisfy, beyond the workload's own needs."""

    commercial_use: bool = True  # require a license that allows commercial use
    allow_restricted_licenses: bool = True  # e.g. user-count caps, use policies
    licenses: list[str] | None = None  # explicit allow list; overrides classification
    providers: list[str] | None = None  # allowed hosts; None: any
    exclude_providers: list[str] = Field(default_factory=list)
    regions: list[str] | None = None  # None: any (most hosts do not publish a region)
    precisions: list[str] = Field(default_factory=lambda: ["bf16", "fp16", "fp8"])
    service_tiers: list[str] = Field(default_factory=lambda: ["standard"])
    variants: list[str] = Field(default_factory=list)  # e.g. batch, tee, free; none by default
    min_uptime: float = 99.0  # percent, last day
    allow_mandatory_reasoning: bool = False
    allow_gated: bool = True
    max_input_per_mtok: float | None = None
    max_output_per_mtok: float | None = None


class Workload(Strict):
    id: str
    description: str
    task_type: TaskType
    sources: list[str] = Field(default_factory=list)  # file:line where the call was found
    request: RequestTemplate
    required: Required = Required()
    traffic: Traffic | None = None
    critical_errors: list[str] = Field(default_factory=list)  # error categories that block a switch
    constraints: Constraints = Constraints()


class WorkloadsFile(Strict):
    version: Literal[1]
    workloads: list[Workload]
