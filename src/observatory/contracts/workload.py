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


class Workload(Strict):
    id: str
    description: str
    task_type: TaskType
    sources: list[str] = Field(default_factory=list)  # file:line where the call was found
    request: RequestTemplate
    required: Required = Required()
    traffic: Traffic | None = None
    critical_errors: list[str] = Field(default_factory=list)  # error categories that block a switch


class WorkloadsFile(Strict):
    version: Literal[1]
    workloads: list[Workload]
