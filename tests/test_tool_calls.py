"""Tool calls: copied from the app, sent to every model, kept, and graded by fixed rules."""

from pathlib import Path

import pytest

from observatory.web import workspace as ws

GET = {"type": "function", "function": {
    "name": "get_order", "description": "Look up an order by id.",
    "parameters": {"type": "object", "properties": {"order_id": {"type": "string"}},
                   "required": ["order_id"]}}}
REFUND = {"type": "function", "function": {
    "name": "issue_refund", "description": "Refund an order. Max $500.",
    "parameters": {"type": "object", "properties": {
        "order_id": {"type": "string"}, "amount": {"type": "number"},
        "reason": {"type": "string"}}, "required": ["order_id", "amount"]}}}
TOOLS = [GET, REFUND]

FILES = {
    "tools.py": '''\
ORDER_ID = {"type": "string"}
OPENAI_TOOLS = [{"type": "function", "function": {
    "name": "get_order", "description": "Look up an order by id.",
    "parameters": {"type": "object", "properties": {"order_id": ORDER_ID},
                   "required": ["order_id"]}}}]
ANTHROPIC_TOOLS = [{
    "name": "get_order", "description": "Look up an order by id.",
    "input_schema": {"type": "object", "properties": {"order_id": ORDER_ID},
                     "required": ["order_id"]}, "cache_control": {"type": "ephemeral"}}]
''',
    "agent.py": '''\
import json

import anthropic
from openai import OpenAI

from tools import ANTHROPIC_TOOLS, OPENAI_TOOLS


def research(ticket):
    client = OpenAI()
    messages = [{"role": "system", "content": "Research."}, {"role": "user", "content": ticket}]
    for _ in range(5):
        msg = client.chat.completions.create(
            model="gpt-5", messages=messages, tools=OPENAI_TOOLS, tool_choice="auto",
            parallel_tool_calls=False).choices[0].message
        if not msg.tool_calls:
            return msg.content
        for call in msg.tool_calls:
            args = json.loads(call.function.arguments or "{}")
            messages.append({"role": "tool", "content": str(args)})


def refund(ticket):
    client = anthropic.Anthropic()
    return client.messages.create(
        model="claude-x", max_tokens=900, tools=ANTHROPIC_TOOLS,
        tool_choice={"type": "any", "disable_parallel_tool_use": True},
        messages=[{"role": "user", "content": ticket}])


def flat(ticket):
    return OpenAI().responses.create(model="gpt-5", input=ticket, tools=[
        {"type": "function", "name": "ping", "parameters": {"type": "object", "properties": {}}}])


def hosted(ticket):
    return OpenAI().responses.create(model="gpt-5", input=ticket, tools=[{"type": "web_search"}])


def built(ticket):
    return OpenAI().chat.completions.create(
        model="gpt-5", tools=[make(t) for t in REGISTRY],
        messages=[{"role": "user", "content": ticket}])


def none(ticket):
    return OpenAI().chat.completions.create(
        model="gpt-5", tools=None, messages=[{"role": "user", "content": ticket}])
''',
}


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "app"
    root.mkdir()
    for name, text in FILES.items():
        (root / name).write_text(text)
    return root


def _request(repo: Path, name: str) -> dict:
    return {c["id"]: c for c in ws.scan(repo)["calls"]}[name]["request"]


# --- copied from the app -------------------------------------------------------------------------

def test_tools_are_read_from_the_code_in_one_shape(repo: Path) -> None:
    research, refund = _request(repo, "research"), _request(repo, "refund")
    assert research["tools"] == refund["tools"] == [GET]
    assert research["settings"] == {"tool_choice": "auto", "parallel_tool_calls": False}
    assert refund["settings"] == {"tool_choice": "required", "parallel_tool_calls": False}
    assert "tools.py" in research["files"] and research["not_copied"] == []
    assert _request(repo, "flat")["tools"][0]["function"]["name"] == "ping"
    assert _request(repo, "none")["tools"] is None


def test_reading_a_tools_arguments_does_not_make_the_answer_json(repo: Path) -> None:
    assert _request(repo, "research")["json_output"] is False


@pytest.mark.parametrize(("name", "why"), [("hosted", "web_search"), ("built", "the tools")])
def test_tools_that_cannot_be_read_are_named_never_guessed(repo: Path, name: str,
                                                           why: str) -> None:
    r = _request(repo, name)
    assert r["tools"] is None and why in " ".join(r["not_copied"])
