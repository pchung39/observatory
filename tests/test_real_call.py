"""Observatory tests the call the app really makes: every call is accounted for, the prompt and
settings are the app's own, and what cannot be copied is said out loud."""

from pathlib import Path

import pytest

from observatory.web import assess as assess_mod
from observatory.web import workspace as ws

FILES = {
    "prompts/sort.md": 'Return only JSON: {"priority": "..."}\nOver $5,000 is urgent.\n',
    "prompts/reply.md": "Write to {name} about:\n{ticket}\nTone: {tone}\n",
    "agent/__init__.py": "",
    "agent/config.py": 'import os\nSORT_MODEL = os.getenv("SORT_MODEL", "claude-sonnet-4-5")\n'
                       'REPLY_MODEL = "openai/gpt-4.1"\nLIMIT = 200\n',
    "agent/triage.py": '''
import json
from pathlib import Path
import anthropic
from . import config
SYSTEM = (Path(__file__).parent.parent / "prompts" / "sort.md").read_text()

def classify(ticket: str) -> dict:
    client = anthropic.Anthropic()
    msg = client.messages.create(
        model=config.SORT_MODEL, max_tokens=config.LIMIT, temperature=0, system=SYSTEM,
        messages=[{"role": "user", "content": f"<ticket>\\n{ticket}\\n</ticket>"}],
    )
    raw = msg.content[0].text.strip().removeprefix("```json").removesuffix("```")
    return json.loads(raw)
''',
    "agent/plan.py": '''
import json
import anthropic
from . import llm
TAGS = ["billing", "login"]

def make_plan(ticket, facts):
    msg = anthropic.Anthropic().messages.create(
        model="claude-sonnet-4-5", max_tokens=700, system="Plan it.",
        messages=[{"role": "user", "content": f"{ticket} {{x}} {TAGS}"},
                  {"role": "assistant", "content": "{"}])
    return json.loads("{" + msg.content[0].text)["steps"]

def execute_step(step, context):
    return llm.complete([
        {"role": "system", "content": "Do one step."},
        {"role": "user", "content": f"So far:\\n{context}\\n\\nStep: {step['goal']}"},
    ], model="openai/gpt-4.1-mini")

def critique(answer):
    return llm.complete([{"role": "user", "content": answer}], model="openai/gpt-4.1",
                        temperature=0, json_mode=True)
''',
    "agent/llm.py": '''
import json
from openai import OpenAI
_client = None

def _router():
    global _client
    if _client is None:
        _client = OpenAI(base_url="https://openrouter.ai/api/v1")
    return _client

def complete(messages, model, temperature=0.2, max_tokens=800, json_mode=False):
    kwargs = {}
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    resp = _router().chat.completions.create(model=model, messages=messages,
        temperature=temperature, max_tokens=max_tokens, **kwargs)
    text = resp.choices[0].message.content or ""
    return json.loads(text) if json_mode else text
''',
    "agent/reply.py": '''
from pathlib import Path
from . import config, llm
TEMPLATE = (Path(__file__).parent.parent / "prompts" / "reply.md").read_text()

def draft_reply(ticket, customer_name, tone="warm"):
    prompt = TEMPLATE.format(ticket=ticket, name=customer_name, tone=tone)
    return llm.complete([{"role": "user", "content": prompt}], model=config.REPLY_MODEL)
''',
    "agent/embeddings.py": '''
from openai import OpenAI
_client = OpenAI()

def embed(texts):
    return _client.embeddings.create(model="text-embedding-3-small", input=texts)
''',
    "agent/guard.py": '''
import httpx
URL = "https://api.groq.com/openai/v1/chat/completions"

def check(ticket):
    r = httpx.post(URL, json={"model": "llama-3.1-8b-instant",
                              "messages": [{"role": "user", "content": ticket}]})
    httpx.post("https://example.com/log", json={"event": "checked"})
    return r.json()["choices"][0]["message"]["content"]
''',
    "agent/refund.py": '''
import anthropic
from .tools import TOOLS

def refund(ticket):
    client = anthropic.Anthropic()
    messages = [{"role": "user", "content": ticket}]
    for _ in range(5):
        resp = client.messages.create(model="claude-sonnet-4-5", max_tokens=1024,
                                      tools=TOOLS, messages=messages)
        messages.append({"role": "assistant", "content": resp.content})
    return resp
''',
    "agent/tools.py": "TOOLS = []\nTOOLS.append(load('refund'))\n",
    "agent/opaque.py": '''
import anthropic
from somewhere import load_prompt

def opaque(ticket):
    return anthropic.Anthropic().messages.create(
        model="claude-sonnet-4-5", max_tokens=50, top_k=5, system=load_prompt("x"),
        messages=[{"role": "user", "content": ticket}])
''',
}


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "app"
    for name, text in FILES.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return root


def _calls(repo: Path) -> dict[str, dict]:
    return {c["id"]: c for c in ws.scan(repo)["calls"]}


# --- every call is accounted for --------------------------------------------------------------

def test_callers_of_a_shared_wrapper_are_each_a_call(repo: Path) -> None:
    calls = _calls(repo)
    assert {"execute-step", "critique", "draft-reply"} <= set(calls)
    c = calls["draft-reply"]
    assert c["snippet"]["path"] == "agent/reply.py"  # where the app asks, not the wrapper
    assert c["harness"]["workload"]["entry"] == "draft_reply"
    assert c["workload"]["call"]["model"]["value"] == "openai/gpt-4.1"


def test_a_model_named_in_a_config_module_is_read(repo: Path) -> None:
    assert _calls(repo)["classify"]["workload"]["call"]["model"]["value"] == "claude-sonnet-4-5"


def test_calls_that_cannot_be_tested_are_listed_not_dropped(repo: Path) -> None:
    whys = {p["path"]: p["why"] for p in ws.scan(repo)["possible"]}
    assert "embeddings" in whys["agent/embeddings.py"]
    assert "plain HTTP" in whys["agent/guard.py"]
    assert sum(p["path"] == "agent/guard.py" for p in ws.scan(repo)["possible"]) == 1


def test_a_call_whose_tools_are_built_elsewhere_is_blocked(repo: Path) -> None:
    calls = _calls(repo)
    assert "tools" in calls["refund"]["unsupported"] and calls["classify"]["unsupported"] is None
    with pytest.raises(ws.WorkspaceError, match="tools"):
        ws.draft_preview(repo, "refund")


# --- the verdict claims no more than the tests show --------------------------------------------

def _model(name: str, **kw: object) -> dict:
    return {"id": name, "name": name, "current": False, "passed": 10, "total": 10,
            "saving": 0.9} | kw


def test_the_advice_is_it_is_a_match_or_keep_yours() -> None:
    cur = _model("Now", current=True)

    def said(**kw: object) -> tuple[str, str]:
        return assess_mod._headline(_model("Open", critical=[], errors=0, broken=[], **kw), [cur])

    assert said(verdict="replace") == (
        "Open is a match.", "It got everything right that Now did.")
    head, sub = assess_mod._headline(
        _model("Open", verdict="close", critical=[], errors=0, broken=["a"]), [cur])
    assert head == "Open is a match."
    assert sub == ("It got as many tests right as Now, with 1 new mistake to read first.")
    head, sub = assess_mod._headline(
        _model("Open", verdict="not_yet", critical=["a"], errors=0, broken=["a"]), [cur])
    assert head == "Keep Now." and sub == (
        "Open came closest, but missed 1 critical test that Now gets right.")


def test_a_match_says_which_critical_tests_neither_model_gets_right() -> None:
    cur, kw = _model("Now", current=True), {"critical": [], "errors": 0, "broken": []}
    _, sub = assess_mod._headline(_model("Open", verdict="replace", shared=["a"], **kw), [cur])
    assert sub == "It got everything right that Now did. Both miss 1 critical test."
    v = assess_mod._verdict({"shared": ["a"], "fixed": [], "format_only": 0, "cutoff": 0, **kw})
    assert v["verdict"] == "replace"
    assert "Misses 1 critical test your model misses too" in v["reasons"]
    assert "No critical misses" not in v["reasons"]


def _judge(broken: int, fixed: int, critical: int = 0, errors: int = 0) -> str:
    def ids(n: int) -> list[str]:
        return [str(i) for i in range(n)]
    return assess_mod._verdict({"broken": ids(broken), "fixed": ids(fixed), "errors": errors,
                                "critical": ids(critical), "format_only": 0, "cutoff": 0}
                               )["verdict"]


def test_each_verdict_follows_one_fixed_rule() -> None:
    assert _judge(broken=0, fixed=0) == "replace"
    assert _judge(broken=1, fixed=1) == "close"  # as many right as yours, one new mistake
    assert _judge(broken=2, fixed=1) == "not_yet"  # fewer right than yours
    assert _judge(broken=1, fixed=3, critical=1) == "not_yet"
    assert _judge(broken=0, fixed=0, errors=1) == "not_yet"


def test_a_close_model_sends_you_to_its_new_mistakes_first() -> None:
    models = [_scored("Yours", 9, current=True), _scored("Open", 9, verdict="close", broken=["a"])]
    step = assess_mod._next(models[1], models, 10)
    assert step["action"] == "copy" and step["read"] == ["a"]


# --- the request is the app's own ---------------------------------------------------------------

def _request(repo: Path, call_id: str) -> dict:
    return _calls(repo)[call_id]["request"]


def test_a_prompt_kept_in_a_file_is_read_with_its_settings(repo: Path) -> None:
    r = _request(repo, "classify")
    assert r["copied"] and r["not_copied"] == []
    assert r["system"] == FILES["prompts/sort.md"]
    assert r["user"] == "<ticket>\n{ticket}\n</ticket>" and r["inputs"] == ["ticket"]
    assert r["settings"] == {"temperature": 0} and r["max_tokens"] == 200
    assert r["parsing"]["code_fence"] is True and r["json_output"] is True
    assert "prompts/sort.md" in r["files"]


def test_literal_braces_constants_and_a_prefilled_answer_are_kept(repo: Path) -> None:
    r = _request(repo, "make-plan")
    assert r["copied"] and r["inputs"] == ["ticket"]
    assert r["user"].format_map({"ticket": "T"}) == "T {x} ['billing', 'login']"
    assert r["prefill"] == "{" and r["parsing"]["prepend"] == "{"


def test_a_wrapper_call_gets_its_callers_prompt_and_the_wrappers_defaults(repo: Path) -> None:
    r = _request(repo, "execute-step")
    assert r["system"] == "Do one step."
    assert r["user"] == "So far:\n{context}\n\nStep: {step_goal}"
    assert r["settings"] == {"temperature": 0.2} and r["max_tokens"] == 800
    assert r["copied"] and r["not_copied"] == []
    c = _request(repo, "critique")
    assert c["settings"] == {"temperature": 0, "response_format": {"type": "json_object"}}
    assert c["json_output"] is True and c["parsing"]["code_fence"] is False


def test_a_format_template_uses_the_callers_names(repo: Path) -> None:
    r = _request(repo, "draft-reply")
    assert r["user"] == "Write to {customer_name} about:\n{ticket}\nTone: {tone}\n"


def test_what_cannot_be_read_is_said_and_never_guessed(repo: Path) -> None:
    r = _request(repo, "opaque")
    assert r["copied"] is False and r["system"] is None
    text = " ".join(r["not_copied"])
    assert "system" in text and "top_k" in text


def test_a_prompt_path_outside_the_project_is_not_read(repo: Path) -> None:
    (repo.parent / "secret.md").write_text("do not read")
    src = (repo / "agent/triage.py").read_text().replace(
        '.parent.parent / "prompts" / "sort.md"', '.parent.parent.parent / "secret.md"')
    (repo / "agent/triage.py").write_text(src)
    r = _request(repo, "classify")
    assert r["copied"] is False and "do not read" not in str(r)


def test_a_prompt_changed_along_the_way_is_not_copied(repo: Path) -> None:
    src = (repo / "agent/reply.py").read_text().replace(
        "    return llm", "    if tone == 'x':\n        prompt += 'Be brief.'\n    return llm")
    (repo / "agent/reply.py").write_text(src)
    assert _request(repo, "draft-reply")["copied"] is False


# --- drafting, saving and sending use it --------------------------------------------------------

DRAFT = {"summary": "s", "system": "GUESSED", "user": "GUESSED {message}", "inputs": ["message"],
         "json_output": False, "critical": [], "sources": [],
         "cases": [{"id": "one", "tags": [], "input": {"ticket": "Refund $6,400", "extra": "x"},
                    "expect": {"priority": "urgent"}, "critical": True}]}
CURRENT = {"model": "anthropic/claude-sonnet-4.5", "name": "Sonnet", "input_per_mtok": 3.0,
           "output_per_mtok": 15.0, "direct": {"provider": "anthropic", "model": "claude-x"}}


def test_the_drafter_gets_the_prompt_file_and_the_real_request(repo: Path) -> None:
    p = ws.draft_preview(repo, "classify")
    assert "prompts/sort.md" in p["files"]
    assert "Over $5,000 is urgent." in p["messages"][1]["content"]


def test_a_drafted_prompt_never_replaces_the_real_one(repo: Path) -> None:
    d = ws._with_request(DRAFT, _calls(repo)["classify"])
    assert d["system"] == FILES["prompts/sort.md"] and "GUESSED" not in d["user"]
    assert d["inputs"] == ["ticket"] and d["cases"][0]["input"] == {"ticket": "Refund $6,400"}
    assert d["json_output"] is True and d["request"]["copied"] is True
    guessed = ws._with_request(DRAFT, _calls(repo)["opaque"])
    assert guessed["system"] == "GUESSED" and guessed["request"]["copied"] is False


def test_the_run_sends_what_the_app_sends(repo: Path) -> None:
    from observatory.contracts import load_project
    from observatory.runner.render import render
    ws.save_tests(repo, "classify", ws._with_request(DRAFT, _calls(repo)["classify"]), CURRENT, 10)
    p = load_project(repo / ".observatory")
    w = p.workload("classify")
    assert w.request.copied is True and w.parsing.code_fence
    plan = ws.estimate(repo, "classify", 1.0)["plan"]
    assert plan["max_output_tokens"] == 200
    req, _ = render(w, p.cases["classify"].cases[0], p.incumbent, repo, max_tokens=200)
    assert req.messages[0]["content"] == FILES["prompts/sort.md"]
    assert req.messages[1]["content"] == "<ticket>\nRefund $6,400\n</ticket>"
    assert req.extra == {"temperature": 0}


def test_a_prefill_is_sent_and_response_format_stays_off_the_anthropic_api(repo: Path) -> None:
    from observatory.contracts import Case, Deployment, RequestTemplate, Workload
    from observatory.runner.render import render
    w = Workload(id="w", description="d", task_type="extraction", request=RequestTemplate(
        system="for {q}", fill_system=True, user="{q}", prefill="{",
        settings={"temperature": 0, "response_format": {"type": "json_object"}}))
    c = Case(id="c", group="c", split="dev", origin="generated", input={"q": "hi"},
             expect=[{"type": "contains", "value": "x"}], confirmed=True)
    d = {"id": "d", "role": "candidate", "model": "m", "base_url": "https://x.test"}
    req, _ = render(w, c, Deployment(**d, provider="openai_compat", params={"temperature": 1}),
                    repo)
    assert [m["content"] for m in req.messages] == ["for hi", "hi", "{"]
    assert req.messages[-1]["role"] == "assistant"
    assert req.extra == {"temperature": 1, "response_format": {"type": "json_object"}}
    req, _ = render(w, c, Deployment(**d, provider="anthropic"), repo)
    assert req.extra == {"temperature": 0}


# --- the grader reads an answer the way the app does --------------------------------------------

@pytest.mark.parametrize("answer, parsing, outcome", [
    ('```json\n{"priority": "urgent"}\n```', {"code_fence": True}, "pass"),
    ('```\n{"priority": "urgent"}\n```', {"code_fence": True}, "pass"),
    ('```json\n{"priority": "urgent"}\n```', {}, "fail"),
    ('Sure! ```json\n{"priority": "urgent"}\n```', {"code_fence": True}, "fail"),
    ('"priority": "urgent"}', {"prepend": "{"}, "pass"),
    ('{"priority": "urgent"}', {"prepend": "{"}, "fail"),
])
def test_the_grader_parses_like_the_app(answer: str, parsing: dict, outcome: str) -> None:
    from observatory.contracts import Case, Parsing, Trial
    from observatory.grading.grade import grade
    c = Case(id="c", group="c", split="dev", origin="generated", input={}, confirmed=True,
             expect=[{"type": "json_object"},
                     {"type": "field_equals", "field": "priority", "value": "urgent"}])
    t = Trial(run_id="r", case_id="c", deployment_id="d", status="ok", output_text=answer)
    assert grade(c, t, Parsing(**parsing)).outcome == outcome


def test_an_assessment_says_when_the_prompt_was_reconstructed(repo: Path) -> None:
    from observatory.contracts import RequestTemplate
    assert "not read from your code" in assess_mod._fidelity(
        RequestTemplate(user="x", copied=False, not_copied=["the system prompt"]))
    assert assess_mod._fidelity(RequestTemplate(user="x", copied=True)) is None
    assert "top_k" in assess_mod._fidelity(
        RequestTemplate(user="x", copied=True, not_copied=["the setting top_k"]))


def test_a_missing_prompt_file_inside_a_longer_prompt_is_not_an_input(repo: Path) -> None:
    src = (repo / "agent/triage.py").read_text().replace("system=SYSTEM", 'system="Hi " + SYSTEM')
    (repo / "agent/triage.py").write_text(src)
    assert _request(repo, "classify")["system"].startswith("Hi Return only JSON")
    (repo / "prompts/sort.md").unlink()
    assert _request(repo, "classify")["copied"] is False


def test_an_unused_branch_of_a_wrapper_does_not_decide_the_answer_format(repo: Path) -> None:
    assert _request(repo, "execute-step")["json_output"] is False
    assert _request(repo, "critique")["json_output"] is True


MODEL = '''
from typing import Literal, Optional
from pydantic import BaseModel, Field

class Fields(BaseModel):
    """What a ticket says."""
    order_ids: list[str]
    customer: Optional[str]
    amount: float | None = None
    mood: Literal["angry", "happy"] = Field(description="How they feel")
    refund: bool = False
'''
CALL = '''
from openai import OpenAI

def fields(ticket):
    r = OpenAI().chat.completions.create(model="gpt-4.1", messages=[
        {"role": "user", "content": ticket}], response_format={"type": "json_schema",
        "json_schema": {"name": "f", "schema": Fields.model_json_schema()}})
    return Fields.model_validate_json(r.choices[0].message.content)
'''


def test_a_simple_pydantic_schema_is_copied_exactly_without_running_it(repo: Path) -> None:
    (repo / "agent/fields.py").write_text(MODEL + CALL)
    space: dict = {}
    exec(MODEL, space)  # the fixture itself, to compare with what pydantic really produces
    r = _request(repo, "fields")
    assert r["not_copied"] == []
    schema = r["settings"]["response_format"]["json_schema"]["schema"]
    assert schema == space["Fields"].model_json_schema()


def test_a_schema_that_is_not_simple_is_reported_not_approximated(repo: Path) -> None:
    (repo / "agent/fields.py").write_text(MODEL.replace("float | None", "Money | None") + CALL)
    r = _request(repo, "fields")
    assert "response_format" not in r["settings"] and "response_format" in r["not_copied"][0]


def _scored(name: str, passed: int, **more: object) -> dict:
    return {"id": name, "name": name, "current": False, "passed": passed, "total": 10,
            "cutoff": 0, "errors": 0, "verdict": "not_yet", "saving": 0.5, "reasons": ["x"]} | more


def test_the_closest_model_is_the_one_that_got_most_right_not_the_cheapest() -> None:
    best = assess_mod._best([_scored("cheap", 1, saving=0.99), _scored("good", 7, saving=0.5)])
    assert best["name"] == "good"


def _match(name: str, cost: float, first: float, total: float, passed: int = 9) -> dict:
    return _scored(name, passed, verdict="replace", broken=[], critical=[], saving=1 - cost,
                   cost_per_call=cost, first_word_ms=first, median_ms=total)


def test_among_matches_what_matters_most_picks_the_winner_and_says_so() -> None:
    cur = _match("Yours", 1.0, 900, 3000) | {"current": True}
    opens = [_match("Cheap", 0.1, 800, 2500), _match("Quick", 0.5, 200, 2000),
             _match("Swift", 0.4, 500, 1000), _match("Right", 0.6, 700, 2900, passed=10)]
    for priority, name, line in (
            ("cost", "Cheap", "Of the 4 matches, it costs the least."),
            ("first_word", "Quick", "Of the 4 matches, it starts answering soonest."),
            ("full_answer", "Swift", "Of the 4 matches, it answers fastest."),
            ("quality", "Right", "Of the 4 matches, it got the most right.")):
        best = assess_mod._best(opens, priority)
        _, sub = assess_mod._headline(best, [cur, *opens], priority=priority)
        assert best["name"] == name and sub.endswith(line) and len(sub) <= 140


def test_a_match_that_is_slower_than_yours_says_so_when_speed_matters() -> None:
    cur = _match("Yours", 1.0, 300, 900) | {"current": True}
    slow = _match("Open", 0.1, 800, 2500)
    for priority, line in (("first_word", "But its first word comes later than yours does now."),
                           ("full_answer", "But it takes longer to answer than yours does now.")):
        assert assess_mod._headline(slow, [cur, slow], priority=priority)[1].endswith(line)
    assert "But" not in assess_mod._headline(slow, [cur, slow], priority="cost")[1]


def test_no_claim_to_be_first_that_another_match_could_dispute() -> None:
    """A model with no new mistakes comes before a cheaper one that made some."""
    cur = _match("Yours", 1.0, 300, 900) | {"current": True}
    clean = _match("Clean", 0.5, 800, 2500)
    cheap = _match("Cheap", 0.1, 800, 2500) | {"verdict": "close", "broken": ["a"]}
    assert assess_mod._best([clean, cheap], "cost") is clean
    assert "Of the" not in assess_mod._headline(clean, [cur, clean, cheap], priority="cost")[1]


def test_no_verdict_when_your_own_model_fails_most_tests() -> None:
    models = [_scored("Yours", 2, current=True), _scored("Open", 2, verdict="replace")]
    head, sub = assess_mod._headline(None, models)
    assert head == "No verdict yet." and "2 of 10" in sub
    step = assess_mod._next(None, models, 10)
    assert step["action"] == "grid" and "Try" not in step["title"]
