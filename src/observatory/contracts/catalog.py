"""The model catalog: open-weight models, the endpoints that serve them, and where each
fact came from.

A candidate is an endpoint (model × host × precision × tier), not a model: the same
model on two hosts can differ in precision, features, limits and price.

Provenance:
- fetched: read from an API (url, time). Snapshot records carry one source each.
- verified: checked by a person (who, time). Stored as patches in an overrides file.
- measured: confirmed by our own probe or run (run id, time). Stored as patches.
When facts conflict, measured beats verified beats fetched.
"""

from datetime import date, datetime
from typing import Any, Literal

from pydantic import Field, model_validator

from ._base import Strict

SourceKind = Literal["fetched", "verified", "measured"]
PRECEDENCE: dict[str, int] = {"fetched": 0, "verified": 1, "measured": 2}


class Source(Strict):
    kind: SourceKind
    at: datetime
    url: str | None = None  # fetched: the API URL; verified: optional reference
    by: str | None = None  # verified: who checked it
    run_id: str | None = None  # measured: the probe or run
    note: str | None = None

    @model_validator(mode="after")
    def _evidence(self) -> "Source":
        if self.kind == "fetched" and not self.url:
            raise ValueError("a fetched fact needs the url it was fetched from")
        if self.kind == "verified" and not self.by:
            raise ValueError("a verified fact needs who verified it")
        if self.kind == "measured" and not self.run_id:
            raise ValueError("a measured fact needs the run that measured it")
        return self


class Score(Strict):
    """A quality score. Never blended; shown with its name and tier."""

    name: str  # e.g. artificial_analysis.intelligence_index
    value: float
    tier: Literal["independent", "self_reported"]
    source: Source


Reasoning = Literal["none", "optional", "mandatory"]


class CatalogModel(Strict):
    id: str  # OpenRouter id without a variant suffix
    name: str
    family: str  # the lineage used for diversity, e.g. "mistral", "llama", "qwen"
    hugging_face_id: str | None = None
    license: str | None = None  # as published; mapped by the licenses table
    params_b: float | None = None  # total parameters, billions
    base_model: str | None = None
    gated: bool | None = None
    context: int | None = None
    input_modalities: list[str] = Field(default_factory=list)
    reasoning: Reasoning | None = None  # None: unknown
    knowledge_cutoff: date | None = None
    released: date | None = None
    expires: date | None = None
    scores: list[Score] = Field(default_factory=list)
    sources: list[Source]

    @model_validator(mode="after")
    def _sourced(self) -> "CatalogModel":
        if not self.sources:
            raise ValueError("a catalog model needs at least one source")
        return self


class Endpoint(Strict):
    model_id: str
    variant: str | None = None  # batch, tee, free, ... (None: the standard route)
    provider: str  # e.g. DeepInfra
    tag: str  # the host's routing tag, e.g. deepinfra/fp8
    precision: str | None = None  # fp8, bf16, fp4, ... None: unknown
    service_tier: str | None = None  # e.g. flex
    input_per_mtok: float | None = None
    output_per_mtok: float | None = None
    context: int | None = None
    max_output: int | None = None
    structured_outputs: bool = False
    response_format: bool = False
    tools: bool = False
    one_call: bool | None = None  # can be told to make one tool call at a time; None: not known
    status_ok: bool | None = None
    uptime_1d: float | None = None  # percent
    latency_ms: float | None = None
    throughput_tps: float | None = None
    region: str | None = None
    source: Source

    @property
    def key(self) -> tuple[str, str | None, str]:
        return (self.model_id, self.variant, self.tag)


class Catalog(Strict):
    version: Literal[1]
    fetched_at: datetime
    models: list[CatalogModel]
    endpoints: list[Endpoint]

    @model_validator(mode="after")
    def _consistent(self) -> "Catalog":
        ids = [m.id for m in self.models]
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        if dupes:
            raise ValueError(f"duplicate model ids: {dupes}")
        known = set(ids)
        keys: set[tuple[str, str | None, str]] = set()
        for e in self.endpoints:
            if e.model_id not in known:
                raise ValueError(f"endpoint {e.tag} names unknown model {e.model_id}")
            if e.key in keys:
                raise ValueError(f"duplicate endpoint {e.key}")
            keys.add(e.key)
        return self


class Target(Strict):
    model: str
    tag: str | None = None  # None: the patch applies to the model
    variant: str | None = None


class Patch(Strict):
    """A verified or measured fact that overrides a fetched one."""

    target: Target
    field: str
    value: Any
    source: Source

    @model_validator(mode="after")
    def _not_fetched(self) -> "Patch":
        if self.source.kind == "fetched":
            raise ValueError("a patch must be verified or measured; fetched facts come from sync")
        return self


class OverridesFile(Strict):
    version: Literal[1]
    patches: list[Patch] = Field(default_factory=list)


class LicenseRule(Strict):
    id: str
    commercial: Literal["allowed", "restricted", "not_allowed"]
    url: str  # where the terms are published
    note: str | None = None  # e.g. "over 700M monthly users need a separate licence"
    aliases: list[str] = Field(default_factory=list)
    reviewed: bool = False  # true once a person has read the terms and confirmed this rule


class LicensesFile(Strict):
    version: Literal[1]
    licenses: list[LicenseRule]

    def lookup(self, license_id: str | None) -> LicenseRule | None:
        if not license_id:
            return None
        wanted = license_id.lower()
        return next((r for r in self.licenses
                     if wanted in (r.id.lower(), *(a.lower() for a in r.aliases))), None)

    @model_validator(mode="after")
    def _unique(self) -> "LicensesFile":
        names = [n.lower() for r in self.licenses for n in (r.id, *r.aliases)]
        dupes = sorted({n for n in names if names.count(n) > 1})
        if dupes:
            raise ValueError(f"duplicate license ids or aliases: {dupes}")
        return self
