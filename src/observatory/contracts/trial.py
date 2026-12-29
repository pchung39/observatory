"""A trial: one attempt of one case on one deployment. Failures are trials too."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, field_serializer

from .case import Case
from .deployment import Deployment
from .workload import Workload


class ToolCall(BaseModel):
    """A tool the model asked for. Observatory records it and never runs it."""

    model_config = ConfigDict(extra="forbid")

    name: str
    arguments: str = ""  # exactly what the model wrote, which may not be valid JSON


class Trial(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    case_id: str
    deployment_id: str
    intervention: str = "none"
    repetition: int = 0
    attempt: int = 1
    status: Literal["sent", "ok", "error"]  # "sent": dispatched, no result recorded yet
    error: str | None = None
    # rate_limit | server_error | connection | timeout | client_error | stream_error
    # | unavailable | interrupted | uncertain
    error_kind: str | None = None
    http_status: int | None = None
    output_text: str | None = None  # the full answer text; None when the attempt failed
    tool_calls: list[ToolCall] | None = None  # None: not recorded (older runs, failed attempts)
    finish_reason: str | None = None  # why the answer ended: stop, length (hit max_tokens), ...
    served_model: str | None = None  # what the server says it ran; None if not reported
    served_provider: str | None = None  # e.g. the host OpenRouter routed to
    input_hash: str | None = None  # sha256 of the rendered request
    # client timings, from time.perf_counter_ns(); missing stays None, never 0
    first_byte_ms: float | None = None
    first_reasoning_ms: float | None = None  # when thinking text started, if the host shows it
    first_content_ms: float | None = None
    total_ms: float | None = None
    # server-reported values stay separate from client timings
    server_timing: dict | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    reasoning_tokens: int | None = None  # hidden reasoning, when the provider reports it
    cost_usd: float | None = None  # reported tokens × price
    reserved_usd: float | None = None  # the ceiling held against the budget before sending
    charged_usd: float | None = None  # what the ledger counts once settled
    raw_request_path: str | None = None
    raw_response_path: str | None = None

    @property
    def key(self) -> tuple[str, str, str, int]:
        """What makes a trial unique for resume: case, deployment, intervention, repetition."""
        return (self.case_id, self.deployment_id, self.intervention, self.repetition)


class Run(BaseModel):
    """What a run covered. Trials point back to it by id."""

    model_config = ConfigDict(extra="forbid")

    id: str
    workload_id: str
    split: Literal["dev", "holdout", "all"]
    deployment_ids: list[str]
    # the models as they were tested, so later project edits cannot change what a run says;
    # empty on runs saved before this was kept
    deployments: list[Deployment] = []
    case_ids: list[str]
    # the tests and the request as they were sent and graded, for the same reason; None and empty
    # on runs saved before these were kept
    workload: Workload | None = None
    cases: list[Case] = []
    case_hashes: dict[str, str] = {}  # what each test sent, including the text of its files
    # with a tryout, the tests every model took first, and who went on to the rest: best first,
    # None until that is decided. "waiting" is a run that stopped after its tryout for that.
    tryout: list[str] = []
    finalists: list[str] | None = None
    sizes: list[str] = []  # other sizes of a finalist, added after the run to take every test
    skipped_unconfirmed: int = 0
    created_at: str
    observatory_version: str
    plan_id: str | None = None
    status: Literal["running", "waiting", "done", "paused_budget", "interrupted",
                    "uncertain"] = "running"
    kind: Literal["screen", "probe", "verify", "investigate"] = "screen"  # older runs
    repeats: int = 1
    max_output_tokens: int = 512
    budget_usd: float | None = None

    @field_serializer("cases")
    def _as_written(self, cases: list[Case]) -> list[dict]:
        """By the names the cases file uses, or a kept JSON schema check could not be read back."""
        return [c.model_dump(mode="json", by_alias=True) for c in cases]
