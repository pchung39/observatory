"""What is measured and when.

Rules (SPEC §7, measurement):
- Only client stamps from time.perf_counter_ns() are used here.
- Server timings (Ollama eval_duration etc.) are ignored; they are stored
  separately and never added to client times.
- A stamp that never happened is None, never 0. A 0 would read as "instant".
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from .events import Event

_NS_PER_MS = 1_000_000
_CLIENT_KINDS = ("first_byte", "first_reasoning", "first_content", "done")


def _ms(start: int | None, end: int | None) -> float | None:
    if start is None or end is None:
        return None
    return (end - start) / _NS_PER_MS


@dataclass(frozen=True)
class ClientTimings:
    sent_ns: int
    first_byte_ns: int | None
    first_content_ns: int | None
    done_ns: int | None
    first_reasoning_ns: int | None = None

    @property
    def first_byte_ms(self) -> float | None:
        """Network + queueing until the server starts answering."""
        return _ms(self.sent_ns, self.first_byte_ns)

    @property
    def first_reasoning_ms(self) -> float | None:
        """Time until thinking text starts. None when there was none, or the host hid it."""
        return _ms(self.sent_ns, self.first_reasoning_ns)

    @property
    def first_content_ms(self) -> float | None:
        """Time to first content: what a user feels as 'it started'. Includes prefill."""
        return _ms(self.sent_ns, self.first_content_ns)

    @property
    def total_ms(self) -> float | None:
        """Sent to done. None if the stream did not finish normally."""
        return _ms(self.sent_ns, self.done_ns)

    @property
    def generation_ms(self) -> float | None:
        """First content to done: roughly the decode phase."""
        return _ms(self.first_content_ns, self.done_ns)


def from_events(events: Iterable[Event]) -> ClientTimings:
    """Take the first occurrence of each client stamp. Ignore everything else."""
    sent: int | None = None
    stamps: dict[str, int] = {}
    for e in events:
        if e.kind == "sent":
            if sent is None:
                sent = e.t_ns
        elif e.kind in _CLIENT_KINDS:
            stamps.setdefault(e.kind, e.t_ns)
    if sent is None:
        raise ValueError("no 'sent' event: cannot compute client timings")
    for kind, t in stamps.items():
        if t < sent:
            raise ValueError(f"{kind} stamp is before sent ({t} < {sent})")
    return ClientTimings(
        sent_ns=sent,
        first_byte_ns=stamps.get("first_byte"),
        first_content_ns=stamps.get("first_content"),
        done_ns=stamps.get("done"),
        first_reasoning_ns=stamps.get("first_reasoning"),
    )
