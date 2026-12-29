"""What the scan says happens to an answer: whether it is checked, and where it goes."""

from pathlib import Path

import pytest

from observatory.discovery.harness import Profile, profile

WRAPPER = '''import json

from openai import OpenAI

client = OpenAI()


def complete(messages, model="gpt-4.1", json_mode=False):
    resp = client.chat.completions.create(model=model, messages=messages)
    text = resp.choices[0].message.content or ""
    return json.loads(text) if json_mode else text
'''

CALLS = '''from app import llm


def reply(ticket):
    return llm.complete([{"role": "user", "content": ticket}])


def step(job, ticket):
    return llm.complete([{"role": "user", "content": f"{ticket} {job['goal']}"}])


def grade(ticket):
    return llm.complete([{"role": "user", "content": ticket}], json_mode=True)
'''

CHECKED = '''from openai import OpenAI
from pydantic import BaseModel


class Fields(BaseModel):
    order: str


def extract(ticket):
    client = OpenAI()
    resp = client.chat.completions.create(
        model="gpt-4.1", messages=[{"role": "user", "content": ticket}])
    return Fields.model_validate_json(resp.choices[0].message.content)


def extract_or_none(ticket):
    client = OpenAI()
    try:
        resp = client.chat.completions.create(
            model="gpt-4.1", messages=[{"role": "user", "content": ticket}])
        return Fields.model_validate_json(resp.choices[0].message.content)
    except ValueError:
        return None
'''

AGENT = '''import json

from openai import OpenAI

TOOLS = []


def research(ticket):
    client = OpenAI()
    messages = [{"role": "user", "content": ticket}]
    while True:
        resp = client.chat.completions.create(model="gpt-4.1", messages=messages, tools=TOOLS)
        msg = resp.choices[0].message
        if not msg.tool_calls:
            return msg.content
        for call in msg.tool_calls:
            args = json.loads(call.function.arguments or "{}")
            messages.append({"role": "tool", "content": args["query"]})
'''

STREAMS = '''import sys

import anthropic


def summary(ticket, out=sys.stdout):
    client = anthropic.Anthropic()
    parts = []
    with client.messages.stream(model="claude-haiku-4-5", max_tokens=300,
                                messages=[{"role": "user", "content": ticket}]) as stream:
        for text in stream.text_stream:
            out.write(text)
            parts.append(text)
    return "".join(parts)


def live(ticket):
    client = anthropic.Anthropic()
    with client.messages.stream(model="claude-haiku-4-5", max_tokens=300,
                                messages=[{"role": "user", "content": ticket}]) as stream:
        for text in stream.text_stream:
            yield text


def ignored(ticket):
    client = anthropic.Anthropic()
    client.messages.create(model="claude-haiku-4-5", max_tokens=300,
                           messages=[{"role": "user", "content": ticket}])
    return ticket
'''

ROWS = '''import json

import anthropic


def rows(ticket):
    client = anthropic.Anthropic()
    msg = client.messages.create(model="claude-haiku-4-5", max_tokens=300,
                                 messages=[{"role": "user", "content": ticket}])
    out = []
    for row in json.loads(msg.content[0].text):
        out.append(row["name"])
    return out
'''


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    for name, text in {"llm": WRAPPER, "calls": CALLS, "checked": CHECKED, "agent": AGENT,
                       "streams": STREAMS, "rows": ROWS}.items():
        path = tmp_path / "app" / f"{name}.py"
        path.parent.mkdir(exist_ok=True)
        path.write_text(text)
    return tmp_path


def use(p: Profile) -> str:
    return p.workload.call.downstream.value


def test_a_validator_that_raises_is_an_answer_check(repo: Path) -> None:
    bad = profile(repo, "extract").on_bad_output
    assert bad.status == "observed" and "app/checked.py:13" in bad.cite
    assert "model_validate_json raises if it does not match the schema" in bad.value
    assert "nothing catches it" in bad.value


def test_a_caught_validator_says_what_happens_instead(repo: Path) -> None:
    bad = profile(repo, "extract_or_none").on_bad_output
    assert "caught" in bad.value and "returns None" in bad.value


@pytest.mark.parametrize("entry", ["reply", "step"])
def test_json_that_is_switched_off_for_this_call_is_not_claimed(repo: Path, entry: str) -> None:
    p = profile(repo, entry)
    assert p.on_bad_output.value.startswith("used as is")
    assert use(p) == "returned to the caller"
    assert p.schema_.value.startswith("free text")


def test_json_that_is_switched_on_for_this_call_is_still_found(repo: Path) -> None:
    p = profile(repo, "grade")
    assert "not JSON" in p.on_bad_output.value
    assert use(p) == "parsed as JSON; returned to the caller"


def test_reading_a_tools_arguments_is_not_reading_the_answer(repo: Path) -> None:
    p = profile(repo, "research")
    assert p.on_bad_output.value.startswith("used as is")
    assert use(p) == "returned to the caller"


def test_a_streamed_answer_is_followed_inside_its_block(repo: Path) -> None:
    p = profile(repo, "summary")
    assert use(p) == "written out as it arrives; returned to the caller"
    assert p.workload.call.downstream.status == "observed"
    assert {"app/streams.py:12", "app/streams.py:14"} <= set(p.workload.call.downstream.cite)


def test_a_streamed_answer_handed_on_piece_by_piece_is_returned(repo: Path) -> None:
    assert use(profile(repo, "live")) == "returned to the caller"


def test_an_answer_nothing_reads_is_still_reported_as_unused(repo: Path) -> None:
    assert use(profile(repo, "ignored")) == "not used after the call"


def test_fields_read_inside_a_loop_over_the_answer_are_kept(repo: Path) -> None:
    p = profile(repo, "rows")
    assert "reads name" in use(p) and "returned to the caller" in use(p)
    assert "lacks name" in p.on_bad_output.value
