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
    "agent/tools.py": "TOOLS = []\n",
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


def test_a_call_with_tools_is_not_supported_yet(repo: Path) -> None:
    calls = _calls(repo)
    assert "tools" in calls["refund"]["unsupported"] and calls["classify"]["unsupported"] is None
    with pytest.raises(ws.WorkspaceError, match="tools"):
        ws.draft_preview(repo, "refund")


# --- the verdict claims no more than the tests show --------------------------------------------

def _model(name: str, **kw: object) -> dict:
    return {"id": name, "name": name, "current": False, "passed": 10, "total": 10,
            "saving": 0.9} | kw


def test_a_clean_run_says_no_problems_found_not_can_do_the_job() -> None:
    cur = _model("Now", current=True)
    head, _ = assess_mod._headline(_model("Open", verdict="replace"), [cur])
    assert head == "Open: no problems found in 10 tests."
    head, _ = assess_mod._headline(_model("Open", verdict="replace", passed=9), [cur])
    assert head == "Open: no new mistakes in 10 tests."
    head, _ = assess_mod._headline(_model("Open", verdict="partial", movable=["a"]), [cur])
    assert "can do" not in head
