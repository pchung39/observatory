"""Cases and their checks. Only confirmed cases count toward a decision."""

from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from ._base import Strict


class JsonObject(Strict):
    type: Literal["json_object"]


class JsonSchemaCheck(Strict):
    type: Literal["json_schema"]
    json_schema: dict[str, Any] = Field(alias="schema")


class FieldEquals(Strict):
    type: Literal["field_equals"]
    field: str  # dotted path into the JSON answer
    value: Any


class FieldIn(Strict):
    type: Literal["field_in"]
    field: str
    values: list[Any]


class ExactText(Strict):
    type: Literal["exact_text"]
    value: str


class Contains(Strict):
    type: Literal["contains"]
    value: str


class Regex(Strict):
    type: Literal["regex"]
    pattern: str


class MaxOutputTokens(Strict):
    type: Literal["max_output_tokens"]
    max: int


class ToolCallCheck(Strict):
    """The reply must call this tool. Only the arguments listed here are compared."""

    type: Literal["tool_call"]
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class NoToolCall(Strict):
    """The reply must not call this tool, or any tool when no name is given."""

    type: Literal["no_tool_call"]
    name: str | None = None


Check = Annotated[
    JsonObject | JsonSchemaCheck | FieldEquals | FieldIn | ExactText | Contains | Regex
    | MaxOutputTokens | ToolCallCheck | NoToolCall,
    Field(discriminator="type"),
]


class KnownWrong(Strict):
    """A wrong answer whose meaning is known in advance, e.g. a staging ID."""

    field: str
    value: Any
    category: str


class Case(Strict):
    id: str
    group: str  # related cases share a group; a group never spans dev and holdout
    split: Literal["dev", "holdout"]
    origin: Literal["fixture", "production", "generated", "written"]
    drafted_by: str | None = None  # the model that wrote it, when one did
    why: str | None = None  # why the answer is right, for whoever reads the test; never sent
    critical: bool = False
    tags: list[str] = Field(default_factory=list)
    control: str | None = None  # the case this one changes, for minimal pairs
    change: str | None = None
    input: dict[str, str]
    files: dict[str, str] = Field(default_factory=dict)  # input read from files, repo-relative
    expect: list[Check] = Field(min_length=1)
    known_wrong: list[KnownWrong] = Field(default_factory=list)
    reference: str | None = None  # baseline output at design time; never graded
    confirmed: bool


    @model_validator(mode="after")
    def _no_shadowing(self) -> "Case":
        both = sorted(set(self.input) & set(self.files))
        if both:
            raise ValueError(f"case {self.id}: in both input and files: {', '.join(both)}")
        return self


class CaseFile(Strict):
    version: Literal[1]
    workload: str
    cases: list[Case]

    @model_validator(mode="before")
    @classmethod
    def _drop_x_keys(cls, data: Any) -> Any:
        """Top-level `x-` keys hold YAML anchors for reuse; they are not data."""
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if not str(k).startswith("x-")}
        return data

    @model_validator(mode="after")
    def _consistent(self) -> "CaseFile":
        seen: set[str] = set()
        splits: dict[str, str] = {}
        for c in self.cases:
            if c.id in seen:
                raise ValueError(f"duplicate case id: {c.id}")
            seen.add(c.id)
            first = splits.setdefault(c.group, c.split)
            if first != c.split:
                raise ValueError(f"group {c.group} is in both dev and holdout")
        for c in self.cases:
            if c.control is not None and c.control not in seen:
                raise ValueError(f"case {c.id}: control {c.control!r} is not a case in this file")
        return self
