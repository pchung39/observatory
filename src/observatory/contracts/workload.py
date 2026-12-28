"""A workload: one kind of model call in the developer's app (SPEC §5)."""

from typing import Literal

from pydantic import Field

from ._base import Strict

TaskType = Literal["classification", "extraction", "retrieval_qa", "agentic"]


class RequestTemplate(Strict):
    """Shared parts of every request. `user` is filled from a case's input with {name}."""

    system: str | None = None
    fill_system: bool = False  # `system` has {placeholders} too, and literal braces doubled
    user: str
    prefill: str | None = None  # the start of the answer, which the app writes itself
    response_format: dict | None = None  # a JSON schema for native enforcement
    settings: dict = Field(default_factory=dict)  # the app's own, e.g. temperature
    tools: list[dict] | None = None  # what the model may call, in OpenAI's chat format
    max_tokens: int | None = None  # the app's own limit on the answer
    # was the prompt read exactly from the app's code? None: written by hand
    copied: bool | None = None
    not_copied: list[str] = Field(default_factory=list)  # what the app sends and we do not


class Parsing(Strict):
    """What the app does to an answer before reading it. The grader does the same."""

    code_fence: bool = False  # it removes a Markdown code fence around the answer
    prepend: str = ""  # it puts this text back in front of the answer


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


class Acceptance(Strict):
    """The bar a switch must clear, agreed before any holdout result is seen (SPEC §7)."""

    min_quality: float = Field(ge=0, le=1)  # pass rate on the holdout
    max_loss: float = Field(ge=0, le=1)  # how much worse than the current model, at most
    max_critical_rate: float = Field(ge=0, le=1)  # upper bound on critical failures
    max_p95_ms: float | None = Field(default=None, gt=0)  # client total time, sequential
    goal: Literal["cost", "latency", "quality"]  # what a switch must improve
    min_improvement: float = Field(default=0.0, ge=0)  # by at least this share
    confidence: float = Field(default=0.95, gt=0.5, lt=1)


class Route(Strict):
    """A hybrid rule: send matching requests to one candidate, the rest to the current
    model. It may use only request inputs, which the app has before any answer."""

    name: str
    send_to: str  # a candidate deployment id
    when: dict[str, list[str]] = Field(min_length=1)  # input name → values that match


# What the user wants from a switch, once the answers are right: a lower bill, a shorter wait for
# the first word, a shorter wait for the whole answer, or the best answers.
Priority = Literal["cost", "first_word", "full_answer", "quality"]


class Workload(Strict):
    id: str
    description: str
    task_type: TaskType
    sources: list[str] = Field(default_factory=list)  # file:line where the call was found
    request: RequestTemplate
    parsing: Parsing = Parsing()
    required: Required = Required()
    traffic: Traffic | None = None
    critical_errors: list[str] = Field(default_factory=list)  # error categories that block a switch
    constraints: Constraints = Constraints()
    acceptance: Acceptance | None = None  # verify refuses to run without it
    hybrid: list[Route] = Field(default_factory=list)
    priority: Priority = "cost"  # decides who gets to try, and ties; never sent to a model


class WorkloadsFile(Strict):
    version: Literal[1]
    workloads: list[Workload]
