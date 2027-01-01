"""What discovery reports: workloads, the facts around each model call, and their status.

Every fact is observed (read directly in the cited code), inferred (a reasoned guess from it)
or unknown (the repo cannot answer it; `note` says what would). Citations are
"path:line" or "path:first-last".
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Status = Literal["observed", "inferred", "unknown"]
Kind = Literal["production", "test", "mock", "example"]
VERSION = "1"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Fact(_Model):
    value: str
    status: Status
    cite: list[str] = Field(default_factory=list)
    note: str | None = None


class CallSite(_Model):
    path: str
    line: int
    function: str | None  # the function that makes the call; None at module level
    kind: Kind
    provider: Fact
    api: str  # e.g. "chat.completions.create"
    model: Fact
    prompt: Fact
    inputs: Fact
    response_format: Fact
    downstream: Fact
    validation: Fact
    retries: Fact
    side_effects: Fact


class Workload(_Model):
    name: str  # a suggested id, from the entry function
    entry: str  # the function the app calls
    path: str
    line: int  # where the entry function is defined
    call: CallSite
    via: list[str] = Field(default_factory=list)  # wrapper functions between entry and call
    asked: str | None = None  # path:line where it calls a shared function with its prompt
    passes_on: bool = False  # only passes a prompt along, and the jobs that use it were not found
    maybe_used: int = 0  # calls that may be of it
    evidence: list[Fact] = Field(default_factory=list)


def reaches(w: Workload, others: list[Workload]) -> Workload:
    """`w`, saying which other providers the same job can go to."""
    p = w.call.provider
    also = sorted({o.call.provider.value for o in others} - {p.value})
    if not also:
        return w
    p = p.model_copy(update={"status": "inferred", "note": (
        f"the app can also send this to {', '.join(also)}; it chooses while it runs")})
    return w.model_copy(update={"call": w.call.model_copy(update={"provider": p})})


class Possible(_Model):
    """A call that may reach a model, but whose provider or API cannot be read statically."""
    path: str
    line: int
    function: str | None
    why: str


class Inventory(_Model):
    version: Literal["1"] = VERSION
    root: str
    files_read: list[str]
    skipped: dict[str, list[str]]
    data: dict[str, int]  # folders holding data files that were counted, not read
    workloads: list[Workload]
    other_calls: list[CallSite]  # tests, mocks and examples: not workloads
    possible: list[Possible]
    notes: list[str] = Field(default_factory=list)


class Caller(_Model):
    """A production call of the workload's entry function."""
    path: str
    line: int
    function: str | None
    passes: Fact  # what it passes in
    uses: Fact  # what it does with the answer


class Profile(_Model):
    """One workload followed upstream and downstream (M6.2). Read-only, like the inventory."""
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    version: Literal["1"] = VERSION
    root: str
    workload: Workload
    upstream: Fact  # who calls the entry, or that nothing in the repo does
    callers: list[Caller]
    schema_: Fact = Field(alias="schema")  # the answer's structure
    null_handling: Fact
    on_bad_output: Fact  # what happens when the answer is malformed
    fallback: Fact
    retries: Fact  # through callers
    side_effects: Fact  # through callers
    unknowns: list[str]  # what the repo cannot answer
