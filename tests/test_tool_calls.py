"""Tool calls: copied from the app, sent to every model, kept, and graded by fixed rules."""

import json
from pathlib import Path

import httpx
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


# --- sent, and what comes back is kept --------------------------------------------------------

def _case(*expect: dict, cid: str = "c") -> "object":
    from observatory.contracts import Case
    return Case(id=cid, group=cid, split="dev", origin="written", input={"ticket": "A-1002"},
                expect=list(expect) or [{"type": "contains", "value": "x"}], confirmed=True)


def _sent(provider: str) -> dict:
    """The body a real adapter would send for a call with tools."""
    from observatory.contracts import Deployment, RequestTemplate, Workload
    from observatory.runner.anthropic_compat import AnthropicCompatAdapter
    from observatory.runner.openai_compat import OpenAICompatAdapter
    from observatory.runner.render import render
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(500)

    w = Workload(id="w", description="d", task_type="agentic", request=RequestTemplate(
        user="{ticket}", tools=TOOLS,
        settings={"tool_choice": "required", "parallel_tool_calls": False}))
    d = Deployment(id="d", role="candidate", model="m", base_url="https://x.test",
                   provider=provider)
    request, _ = render(w, _case(), d, Path("."))
    kind = AnthropicCompatAdapter if provider == "anthropic" else OpenAICompatAdapter
    list(kind(base_url="https://x.test", transport=httpx.MockTransport(handler)).stream(request))
    return seen[0]


def test_every_model_gets_the_same_tools_in_its_own_format() -> None:
    openai, anthropic = _sent("openai_compat"), _sent("anthropic")
    assert openai["tools"] == TOOLS and openai["tool_choice"] == "required"
    assert openai["parallel_tool_calls"] is False
    assert anthropic["tools"][0] == {
        "name": "get_order", "description": "Look up an order by id.",
        "input_schema": GET["function"]["parameters"]}
    assert anthropic["tool_choice"] == {"type": "any", "disable_parallel_tool_use": True}
    assert "parallel_tool_calls" not in anthropic


@pytest.mark.parametrize(("choice", "becomes"), [
    ({"tool_choice": "auto"}, {"type": "auto"}), ({"tool_choice": "none"}, {"type": "none"}),
    ({"tool_choice": {"type": "function", "function": {"name": "ping"}}},
     {"type": "tool", "name": "ping"}),
    ({"parallel_tool_calls": False}, {"type": "auto", "disable_parallel_tool_use": True}),
    ({"tool_choice": "none", "parallel_tool_calls": False}, {"type": "none"}),
    ({"parallel_tool_calls": True}, None)])
def test_a_tool_choice_is_translated_for_anthropic(choice: dict, becomes: dict | None) -> None:
    from observatory.runner.anthropic_compat import AnthropicCompatAdapter
    from observatory.runner.events import ChatRequest
    body = AnthropicCompatAdapter(base_url="https://x.test")._body(
        ChatRequest(model="m", messages=[], tools=TOOLS, extra=dict(choice)))
    assert body.get("tool_choice") == becomes and "parallel_tool_calls" not in body


def _replay(tmp_path: Path, reply: dict, expect: dict | None = None) -> "object":
    """One saved result, through the real runner and an offline model."""
    import yaml

    from observatory.contracts import load_project
    from observatory.runner.run import run_workload
    from observatory.runner.store import Store
    obs = tmp_path / ".observatory"
    (obs / "cases").mkdir(parents=True)
    (obs / "workloads.yaml").write_text(yaml.safe_dump({"version": 1, "workloads": [{
        "id": "w", "description": "d", "task_type": "agentic", "required": {"tools": True},
        "request": {"user": "{ticket}", "tools": TOOLS}}]}))
    (obs / "deployments.yaml").write_text(yaml.safe_dump({"version": 1, "deployments": [
        {"id": "now", "role": "incumbent", "provider": "offline", "model": "m",
         "script": "now.yaml"}]}))
    (obs / "cases" / "w.yaml").write_text(yaml.safe_dump({"version": 1, "workload": "w", "cases": [
        {"id": "c", "group": "c", "split": "dev", "origin": "written", "confirmed": True,
         "input": {"ticket": "A-1002"},
         "expect": [expect or {"type": "contains", "value": "x"}]}]}))
    (obs / "now.yaml").write_text(yaml.safe_dump({"version": 1, "responses": {"c": reply}}))
    run_workload(load_project(obs), "w")
    store = Store(obs / "runs" / "observatory.db")
    try:
        return store.trials(store.list_runs()[-1].id)[0]
    finally:
        store.close()


def test_the_calls_a_model_makes_are_saved_with_the_result(tmp_path: Path) -> None:
    t = _replay(tmp_path, {"text": "", "finish_reason": "tool_calls", "tool_calls": [
        {"name": "get_order", "arguments": '{"order_id": "A-1002"}'}]})
    assert [(c.name, c.arguments) for c in t.tool_calls] == [
        ("get_order", '{"order_id": "A-1002"}')]
    assert t.first_content_ms is not None  # a call is an answer, so its time counts
    raw = (tmp_path / ".observatory" / t.raw_request_path).read_text()
    assert json.loads(raw)["tools"] == TOOLS


def test_no_calls_and_not_recorded_are_told_apart(tmp_path: Path) -> None:
    from observatory.contracts import Trial
    assert _replay(tmp_path, {"text": "Which order?"}).tool_calls == []
    assert Trial(run_id="r", case_id="c", deployment_id="d", status="ok").tool_calls is None


def test_tools_count_toward_the_cost_and_the_context(tmp_path: Path) -> None:
    from observatory.contracts import Deployment
    from observatory.runner.estimate import estimate
    from observatory.runner.events import ChatRequest
    d = Deployment(id="d", role="candidate", provider="openai_compat", model="m",
                   base_url="https://x.test", price={"input_per_mtok": 1, "output_per_mtok": 1,
                                                     "source": "s", "as_of": "2026-01-01"})
    bare = ChatRequest(model="m", messages=[{"role": "user", "content": "hi"}])
    armed = ChatRequest(model="m", messages=bare.messages, tools=TOOLS)
    assert estimate(armed, d).input_tokens_ceiling > estimate(bare, d).input_tokens_ceiling + 300
    assert estimate(armed, d).typical_usd > estimate(bare, d).typical_usd
