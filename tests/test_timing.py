import pytest

from observatory.runner.events import Event
from observatory.runner.timing import ClientTimings, from_events

MS = 1_000_000  # ns per ms


def ev(kind: str, t_ms: float, **data: object) -> Event:
    return Event(kind=kind, t_ns=int(t_ms * MS), data=dict(data))


def test_full_stream_gives_all_timings() -> None:
    t = from_events(
        [
            ev("sent", 0),
            ev("first_byte", 40),
            ev("first_content", 100),
            ev("usage", 900, prompt_tokens=10, completion_tokens=20),
            ev("done", 1000),
        ]
    )
    assert t == ClientTimings(sent_ns=0, first_byte_ns=40 * MS, first_content_ns=100 * MS,
                              done_ns=1000 * MS)
    assert t.first_byte_ms == 40
    assert t.first_content_ms == 100
    assert t.total_ms == 1000
    assert t.generation_ms == 900


def test_missing_stamps_are_none_not_zero() -> None:
    t = from_events([ev("sent", 5), ev("first_byte", 10), ev("error", 12, message="boom")])
    assert t.first_content_ns is None
    assert t.first_content_ms is None
    assert t.done_ns is None
    assert t.total_ms is None
    assert t.generation_ms is None


def test_server_timings_are_ignored() -> None:
    events = [
        ev("sent", 0),
        ev("first_content", 50),
        ev("done", 60),
    ]
    with_server = events[:2] + [ev("server_timing", 55, eval_duration=999_999_999)] + events[2:]
    assert from_events(with_server) == from_events(events)


def test_first_occurrence_wins() -> None:
    t = from_events([ev("sent", 0), ev("first_content", 10), ev("first_content", 20),
                     ev("done", 30)])
    assert t.first_content_ms == 10


def test_requires_sent_event() -> None:
    with pytest.raises(ValueError, match="sent"):
        from_events([ev("first_byte", 1)])


def test_stamp_before_sent_rejected() -> None:
    with pytest.raises(ValueError, match="before sent"):
        from_events([ev("sent", 10), ev("first_byte", 5)])


def test_thinking_starts_at_its_own_stamp_and_is_none_when_there_was_none() -> None:
    t = from_events([ev("sent", 0), ev("first_reasoning", 30), ev("first_content", 90),
                     ev("done", 100)])
    assert t.first_reasoning_ms == 30
    assert from_events([ev("sent", 0), ev("done", 9)]).first_reasoning_ms is None
