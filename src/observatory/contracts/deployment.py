"""A deployment: a model served somewhere, with the settings that affect results."""

from datetime import date
from typing import Literal

from pydantic import Field, model_validator

from ._base import Strict

Provider = Literal["offline", "openai_compat", "anthropic"]


class Price(Strict):
    input_per_mtok: float
    output_per_mtok: float
    source: str
    as_of: date


class Deployment(Strict):
    id: str  # short and stable: used in commands, files and plans
    name: str | None = None  # how reports show it, e.g. "Mistral Small 3.2"; display only
    role: Literal["incumbent", "candidate"]
    provider: Provider
    model: str
    revision: str | None = None  # unknown stays None
    host: str | None = None  # the upstream host it is pinned to, e.g. DeepInfra
    precision: str | None = None
    context: int | None = None
    base_url: str | None = None
    api_key_env: str | None = None  # the name of an environment variable, never the key
    params: dict = Field(default_factory=dict)  # decoding parameters, merged into the request
    price: Price | None = None
    public_score: float | None = None  # from the model list when it was picked; changes no answer
    script: str | None = None  # offline only: scripted responses, relative to .observatory/

    @property
    def display_name(self) -> str:
        """The name people read: `name`, else the model without its "org/" prefix."""
        return self.name or self.model.split("/")[-1]

    @model_validator(mode="after")
    def _provider_fields(self) -> "Deployment":
        if self.provider == "offline" and not self.script:
            raise ValueError("an offline deployment needs a script")
        if self.provider != "offline" and not self.base_url:
            raise ValueError(f"a {self.provider} deployment needs a base_url")
        return self


class DeploymentsFile(Strict):
    version: Literal[1]
    deployments: list[Deployment]
