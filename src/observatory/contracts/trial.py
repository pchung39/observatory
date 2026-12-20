"""A trial: one attempt of one case on one deployment. Failures are trials too."""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class Trial(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    case_id: str
    deployment_id: str
    intervention: str = "none"
    repetition: int = 0
    attempt: int = 1
    status: Literal["ok", "error"]
    error: str | None = None
    input_hash: str | None = None  # sha256 of the rendered request
    # client timings, from time.perf_counter_ns(); missing stays None, never 0
    first_byte_ms: float | None = None
    first_content_ms: float | None = None
    total_ms: float | None = None
    # server-reported values stay separate from client timings
    server_timing: dict | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None
    raw_request_path: str | None = None
    raw_response_path: str | None = None

    @property
    def key(self) -> tuple[str, str, str, int]:
        """What makes a trial unique for resume: case, deployment, intervention, repetition."""
        return (self.case_id, self.deployment_id, self.intervention, self.repetition)
