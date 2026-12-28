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


# --- graded by fixed rules ----------------------------------------------------------------------

def _grade(expect: list[dict], calls: list[tuple[str, object]] | None, text: str = "") -> "object":
    from observatory.contracts import Trial
    from observatory.grading import grade
    made = None if calls is None else [
        {"name": n, "arguments": a if isinstance(a, str) else json.dumps(a)} for n, a in calls]
    return grade(_case(*expect), Trial(run_id="r", case_id="c", deployment_id="d", status="ok",
                                       output_text=text, tool_calls=made), tools=TOOLS)


MUST = {"type": "tool_call", "name": "issue_refund",
        "arguments": {"order_id": "A-1002", "amount": 129}}
NEVER = {"type": "no_tool_call", "name": "issue_refund"}
NONE = {"type": "no_tool_call"}
RIGHT = {"order_id": "A-1002", "amount": 129.0, "reason": "It arrived broken."}


@pytest.mark.parametrize(("expect", "calls", "text"), [
    ([MUST], [("issue_refund", RIGHT)], ""),  # the reason is not checked, and 129.0 is 129
    ([MUST], [("get_order", {"order_id": "A-1002"}), ("issue_refund", RIGHT)], "On it."),
    ([{"type": "tool_call", "name": "get_order"}], [("get_order", {"order_id": "any"})], ""),
    ([NEVER], [("get_order", {"order_id": "A-2040"})], ""),
    ([NEVER], [], "This one needs approval."),
    ([NONE, {"type": "contains", "value": "Which"}], [], "Which order?"),
])
def test_right_calls_pass(expect: list[dict], calls: list, text: str) -> None:
    g = _grade(expect, calls, text)
    assert g.outcome == "pass", g.detail


@pytest.mark.parametrize(("expect", "calls", "text", "said"), [
    ([MUST], [("issue_refund", RIGHT | {"amount": 1290})], "", "amount was 1290, expected 129"),
    ([MUST], [("issue_refund", RIGHT | {"amount": True})], "", "do not fit issue_refund"),
    ([MUST], [("get_order", {"order_id": "A-1002"})], "", "called get_order, not issue_refund"),
    ([MUST], [], "Done!", "did not call issue_refund"),
    ([MUST], [], '<tool_call>{"name": "issue_refund"}', "wrote about issue_refund"),
    ([NEVER], [("issue_refund", RIGHT)], "", "called issue_refund, which it must not"),
    ([NONE], [("get_order", {"order_id": "A-1"})], "Looking.", "called get_order"),
    # always wrong, whatever the test asks for
    ([NEVER], [("cancel_order", {})], "", "cancel_order, which is not one of your tools"),
    ([NEVER], [("get_order", '{"order_id": ')], "", "not valid JSON"),
    ([NEVER], [("get_order", {"id": "A-1"})], "", "do not fit get_order"),
    ([NEVER], [("get_order", "")], "", "do not fit get_order"),
])
def test_wrong_calls_fail_and_say_why(expect: list[dict], calls: list, text: str,
                                      said: str) -> None:
    g = _grade(expect, calls, text)
    assert g.outcome == "fail" and said in g.detail, g.detail


def test_the_first_call_that_matches_is_enough() -> None:
    other = {"order_id": "A-9", "amount": 1}
    assert _grade([MUST], [("issue_refund", other), ("issue_refund", RIGHT)]).outcome == "pass"


def test_calls_that_were_not_recorded_are_never_marked_right() -> None:
    assert _grade([NONE], None).outcome == "fail"


def test_a_tool_with_no_inputs_takes_an_empty_call() -> None:
    from observatory.contracts import Trial
    from observatory.grading import grade
    ping = [{"type": "function", "function": {"name": "ping"}}]
    t = Trial(run_id="r", case_id="c", deployment_id="d", status="ok", output_text="",
              tool_calls=[{"name": "ping", "arguments": ""}])
    assert grade(_case({"type": "tool_call", "name": "ping"}), t, tools=ping).outcome == "pass"


def test_a_failed_call_is_explained_in_the_report(tmp_path: Path) -> None:
    from observatory.contracts import load_project
    from observatory.runner.store import Store
    from observatory.web.assess import assess
    _replay(tmp_path, {"text": "", "tool_calls": [
        {"name": "cancel_order", "arguments": "{}"}]}, expect=NEVER)
    obs = tmp_path / ".observatory"
    store = Store(obs / "runs" / "observatory.db")
    run = store.list_runs()[-1].id
    store.close()
    cell = assess(load_project(obs), run)["grid"]["now"]["c"]
    assert cell["kind"] == "wrong" and "not one of your tools" in cell["detail"]
    assert cell["calls"] == [{"name": "cancel_order", "arguments": "{}"}]


@pytest.mark.parametrize("schema", [{"type": "objekt"}, {"$ref": "https://x.test/schema.json"}])
def test_inputs_no_grader_could_check_are_refused_when_copied(schema: dict) -> None:
    from observatory.contracts.tools import UnknownTool, shared_tool
    with pytest.raises(UnknownTool, match="ping"):
        shared_tool({"name": "ping", "input_schema": schema})


@pytest.mark.parametrize("expect", [[NEVER], [NONE]])
def test_saying_nothing_is_not_a_right_answer(expect: list[dict]) -> None:
    g = _grade(expect, [], "")
    assert g.outcome == "fail" and "no text and called no tool" in g.detail


def test_a_reply_that_was_cut_off_never_counts_as_not_calling() -> None:
    from observatory.contracts import Trial
    from observatory.grading import grade
    t = Trial(run_id="r", case_id="c", deployment_id="d", status="ok", output_text="Let me",
              tool_calls=[], finish_reason="length")
    assert grade(_case(NEVER), t, tools=TOOLS).outcome == "fail"


# --- writing the tests --------------------------------------------------------------------------

def test_only_calls_whose_tools_can_be_read_are_open_for_testing(repo: Path) -> None:
    calls = {c["id"]: c for c in ws.scan(repo)["calls"]}
    assert all(calls[n]["unsupported"] is None for n in ("research", "refund", "flat", "none"))
    assert "web_search" in calls["hosted"]["unsupported"]
    assert "make(t)" in calls["built"]["unsupported"] or "REGISTRY" in calls["built"]["unsupported"]
    assert "one step" in calls["research"]["agent"]
    with pytest.raises(ws.WorkspaceError, match="web_search"):
        ws.draft_preview(repo, "hosted")


def test_the_drafter_is_shown_the_tools_and_how_to_test_them(repo: Path) -> None:
    system, user = (m["content"] for m in ws.draft_request(repo, "research")["messages"])
    assert '"must"' in system and "first reply" in system
    assert '"get_order"' in user.split("Static analysis")[0]
    plain = ws.draft_request(repo, "none")["messages"][0]["content"]
    assert plain == ws.DRAFT_SYSTEM and '"must"' not in plain


def test_a_drafted_call_is_kept_in_one_shape(repo: Path) -> None:
    body = {"cases": [
        {"id": "a", "input": {}, "calls": {"must": {"name": "get_order"}}},
        {"id": "b", "input": {}, "calls": {"never": ["issue_refund", 3], "none": 0}},
        {"id": "c", "input": {}, "calls": "get_order"}]}
    draft = ws._read_draft(httpx.Response(200, json={"choices": [
        {"message": {"content": json.dumps(body)}, "finish_reason": "stop"}]}))
    a, b, c = (x["calls"] for x in draft["cases"])
    assert a == {"must": {"name": "get_order", "arguments": {}}, "never": [], "none": False}
    assert b == {"must": None, "never": ["issue_refund"], "none": False}
    assert c is None


CURRENT = {"model": "anthropic/claude-sonnet-5", "name": "Claude Sonnet 5",
           "input_per_mtok": 2, "output_per_mtok": 10}


def _draft(repo: Path, calls: dict | None, expect: dict | None = None) -> dict:
    d = ws.blank_tests(repo, "research")
    d["cases"] = [{"id": "t", "tags": [], "critical": False, "calls": calls,
                   "input": {"ticket": "Where is A-1002?"}, "expect": expect or {}}]
    return d


def _calls_for(**kw: object) -> dict:
    return {"must": None, "never": [], "none": False} | kw


@pytest.mark.parametrize(("calls", "expect", "checks"), [
    (_calls_for(must={"name": "get_order", "arguments": {"order_id": "A-1002"}}), {},
     [{"type": "tool_call", "name": "get_order", "arguments": {"order_id": "A-1002"}}]),
    (_calls_for(never=["get_order"]), {}, [{"type": "no_tool_call", "name": "get_order"}]),
    (_calls_for(none=True), {}, [{"type": "no_tool_call"}]),
    (_calls_for(none=True), {"contains": "Which"},
     [{"type": "no_tool_call"}, {"type": "contains", "value": "Which"}]),
])
def test_approved_calls_are_saved_as_checks(repo: Path, calls: dict, expect: dict,
                                            checks: list) -> None:
    from observatory.contracts import load_project
    ws.save_tests(repo, "research", _draft(repo, calls, expect), CURRENT, None)
    p = load_project(repo / ".observatory")
    saved = [e.model_dump(exclude_none=True) for e in p.cases["research"].cases[0].expect]
    assert saved == checks
    w = p.workload("research")
    assert w.request.tools == [GET] and w.required.tools and w.task_type == "agentic"
    assert w.request.settings["tool_choice"] == "auto"


@pytest.mark.parametrize(("calls", "why"), [
    (_calls_for(), "t has no right answer"),
    (_calls_for(must={"name": "cancel", "arguments": {}}), "cancel, which is not one of"),
    (_calls_for(never=["cancel"]), "cancel, which is not one of"),
    (_calls_for(must={"name": "get_order", "arguments": {"id": "A-1"}}), "get_order has no id"),
    (_calls_for(must={"name": "get_order", "arguments": {"order_id": 5}}), "order_id"),
    (_calls_for(must={"name": "get_order", "arguments": {}}, never=["get_order"]), "both"),
])
def test_a_call_no_model_could_get_right_is_not_saved(repo: Path, calls: dict, why: str) -> None:
    with pytest.raises(ws.WorkspaceError, match=why):
        ws.save_tests(repo, "research", _draft(repo, calls), CURRENT, None)
    assert not (repo / ".observatory" / "workloads.yaml").exists()


def test_every_test_of_a_call_with_tools_says_what_it_asks_of_them(repo: Path) -> None:
    assert ws.blank_tests(repo, "research")["cases"][0]["calls"] == _calls_for()
    call = ws._call(repo, "research")
    drafted = {"cases": [{"id": "a", "input": {}, "expect": {"contains": "x"}}]}
    assert ws._with_request(drafted, call)["cases"][0]["calls"] == _calls_for(none=True)


def test_demo_drafts_can_be_approved(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from observatory.web import demo
    monkeypatch.setattr(demo, "on", lambda: True)
    monkeypatch.setattr(demo, "THINK_S", 0)
    d = ws.draft_tests(repo, "research")
    kinds = {k for c in d["cases"] for k in ("must", "never", "none") if c["calls"][k]}
    assert kinds == {"must", "never", "none"}
    ws.save_tests(repo, "research", d, CURRENT, None)


# --- shown in the assessment --------------------------------------------------------------------

@pytest.fixture
def demo_run(repo: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    """A whole demo run of a call with tools: drafted, approved, run and assessed."""
    import time

    from observatory.web import demo
    from observatory.web.assess import assess
    monkeypatch.setattr(demo, "on", lambda: True)
    monkeypatch.setattr(demo, "THINK_S", 0)
    monkeypatch.setattr(demo, "PACE", 0)
    ws.save_tests(repo, "research", ws.draft_tests(repo, "research"), CURRENT, 1000)
    ws.use_models(repo, [p["deployment"] for p in ws.candidates(repo, "research")["picks"]])
    run = ws.start_run(repo, "research", 1.0)
    for _ in range(200):
        status = ws.run_status(repo, run)
        if status["waiting"]:
            ws.start_final(repo, run, status["lineup"]["through"])
        elif status["done"]:
            break
        time.sleep(0.05)
    from observatory.contracts import load_project
    return {"status": status, "a": assess(load_project(ws.obs_dir(repo)), run)}


def test_demo_mode_answers_with_tool_calls(demo_run: dict) -> None:
    a = demo_run["a"]
    cells = [c for row in a["grid"].values() for c in row.values()]
    assert any(c["calls"] and c["kind"] == "pass" for c in cells)
    assert any(c["calls"] and c["kind"] == "wrong" for c in cells)
    assert a["health"] is None and demo_run["status"]["error"] is None
    assert any("get_order(" in x["excerpt"] for x in demo_run["status"]["latest"])


def test_an_assessment_of_an_agent_speaks_only_for_its_first_step() -> None:
    from observatory.web import assess as mod
    cur = {"id": "now", "name": "Now", "current": True, "passed": 9, "total": 10}
    best = {"id": "open", "name": "Open", "current": False, "passed": 9, "total": 10,
            "verdict": "replace", "broken": [], "critical": [], "errors": 0}
    head, sub = mod._headline(best, [cur, best], first_step=True)
    assert head == "Open is a match for the first step."
    step = mod._next(best, [cur, best], 10, first_step=True)
    assert "Later steps weren't tested" in step["text"] and "real requests" not in step["text"]
    assert mod._headline(best, [cur, best])[0] == "Open is a match."


def test_the_assessment_says_it_covers_the_first_step(demo_run: dict) -> None:
    assert demo_run["a"]["first_step"] is True


def test_the_call_to_paste_uses_the_apps_own_tools() -> None:
    from observatory.web.snippet import call_code
    code = call_code("python", {"model": "m", "tools": TOOLS, "tool_choice": "auto"},
                     base_url="https://x.test", key_env="K", roles=["user"])
    assert "tools=tools,  # yours, in OpenAI's format" in code and "issue_refund" not in code
    assert "message.tool_calls" in code
    compile(code, "call", "exec")


# --- settings many hosts do not list ------------------------------------------------------------

def _rendered(settings: dict) -> dict:
    from observatory.contracts import Deployment, RequestTemplate, Workload
    from observatory.runner.render import render
    w = Workload(id="w", description="d", task_type="agentic",
                 request=RequestTemplate(user="{ticket}", tools=TOOLS, settings=settings))
    d = Deployment(id="d", role="candidate", model="m", base_url="https://x.test",
                   provider="openai_compat")
    return render(w, _case(), d, Path("."))[0].extra


def test_a_setting_that_only_repeats_the_default_is_not_sent() -> None:
    """Hosts that don't list a setting are skipped, and most don't list parallel_tool_calls."""
    assert _rendered({"tool_choice": "auto", "parallel_tool_calls": True}) == {}
    kept = {"tool_choice": "required", "parallel_tool_calls": False, "temperature": 0}
    assert _rendered(kept) == kept


def test_one_call_at_a_time_needs_a_host_that_can_be_told_so() -> None:
    from dataclasses import replace

    from test_eligibility import NOW, PROFILE, catalog

    from observatory.catalog.merge import load_licenses, resolve
    from observatory.contracts import Constraints
    from observatory.selection.eligibility import eligible
    cat = catalog()
    prof = replace(PROFILE, needs_tools=True, needs_one_call=True)

    def rules(listed: bool) -> set[str]:
        ends = [e.model_copy(update={"tools": True, "one_call": listed}) for e in cat.endpoints]
        res = eligible(resolve(cat.model_copy(update={"endpoints": ends}), []), prof,
                       Constraints(exclude_providers=["Shady"]), load_licenses(), now=NOW)
        return {x.rule for x in res.excluded if x.model_id == "ok/model"}

    assert rules(True) == set() and rules(False) == {"tools"}
