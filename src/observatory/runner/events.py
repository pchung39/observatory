"""The one interface every provider is reached through, real or offline."""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

EventKind = Literal[
    "sent",  # request bytes handed to the network
    "first_byte",  # first response bytes arrived (status line / headers)
    "first_reasoning",  # first non-empty thinking text, when the host shows it
    "first_content",  # first non-empty content or tool-call delta
    "tool_call",  # a complete tool call
    "usage",  # token counts reported by the server
    "server_timing",  # server-side timings; never mixed into client times
    "done",  # stream finished normally
    "error",  # stream failed; data["message"] says why
]


class MissingKey(Exception):
    """A deployment names an API-key environment variable that is not set."""


def read_key(env_name: str | None) -> str | None:
    """Return the key from the named environment variable, or fail loudly if it is unset."""
    if not env_name:
        return None
    key = os.environ.get(env_name)
    if not key:
        raise MissingKey(f"environment variable {env_name} is not set")
    return key


@dataclass(frozen=True)
class Event:
    kind: EventKind | str
    t_ns: int  # time.perf_counter_ns() on the client
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ChatRequest:
    model: str
    messages: list[dict[str, Any]]
    max_tokens: int = 512
    tools: list[dict[str, Any]] | None = None
    extra: dict[str, Any] = field(default_factory=dict)  # deployment params, merged into the body
    metadata: dict[str, Any] = field(default_factory=dict)  # e.g. case_id; never sent


class Adapter(Protocol):
    def stream(self, request: ChatRequest) -> Iterator[Event]:
        """Yield timestamped events. Must end with exactly one `done` or `error`.

        Never raises for endpoint failures: they become an `error` event so the
        attempt is recorded, not dropped.
        """
        ...

    @property
    def raw_request(self) -> dict[str, Any]:
        """The exact request body of the last stream() call."""
        ...

    @property
    def raw_response(self) -> str:
        """The exact response bytes (decoded) of the last stream() call."""
        ...
