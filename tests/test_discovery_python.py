"""Discovery on Python repos: what it finds, and what it must not claim (M6.1).

The expected support-logs facts live here, never in the shipped skill. Each small repo is
written to a temp folder, so its code is never imported, linted or collected by pytest.
"""

import os
import shutil
from pathlib import Path

import pytest

from observatory.discovery import discover

SUPPORT = Path(__file__).parent.parent / "examples" / "support-logs"


def make(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


@pytest.fixture
def support(tmp_path: Path) -> Path:
    """A clean copy: the app and its logs, without .observatory/ (the answer key)."""
    repo = tmp_path / "support-logs"
    shutil.copytree(SUPPORT / "app", repo / "app")
    shutil.copytree(SUPPORT / "logs", repo / "logs")
    return repo


# --- the golden fixture -------------------------------------------------------------------

def test_support_logs_has_one_workload_with_cited_facts(support: Path) -> None:
    inv = discover(support)
    assert inv.files_read == ["app/lookup.py"] and inv.data == {"logs": 11}
    assert len(inv.workloads) == 1 and not inv.other_calls and not inv.possible
    w = inv.workloads[0]
    assert (w.entry, w.path, w.line, w.via) == ("lookup", "app/lookup.py", 18, [])
    c = w.call
    assert (c.path, c.line, c.kind, c.api) == (
        "app/lookup.py", 20, "production", "chat.completions.create")
    assert (c.provider.value, c.provider.status) == ("OpenAI", "observed")
    assert "app/lookup.py:15" in c.provider.cite


def test_an_env_override_leaves_the_runtime_model_unknown(support: Path) -> None:
    model = discover(support).workloads[0].call.model
    assert model.status == "unknown" and model.value == "frontier-model"
    assert "LOOKUP_MODEL" in (model.note or "") and "fallback" in (model.note or "")
    assert model.cite == ["app/lookup.py:21"]


def test_prompt_inputs_and_format_are_traced(support: Path) -> None:
    c = discover(support).workloads[0].call
    assert c.prompt.status == "observed"
    assert "SYSTEM" in c.prompt.value and "app/lookup.py:9-13" in c.prompt.cite
    assert "logs" in c.prompt.value and "question" in c.prompt.value
    assert "log_path.read_text()" in c.inputs.value and "app/lookup.py:19" in c.inputs.cite
    assert "question" in c.inputs.value
    assert c.response_format.value == "{'type': 'json_object'}"
    assert c.response_format.cite == ["app/lookup.py:26"]


def test_the_answer_is_followed_downstream(support: Path) -> None:
    c = discover(support).workloads[0].call
    assert "JSON" in c.downstream.value and "deployment_id" in c.downstream.value
    assert "returned" in c.downstream.value and "app/lookup.py:28" in c.downstream.cite
    assert c.validation.value.startswith("none") and c.validation.status == "observed"
    assert c.retries.status == "unknown"
    assert c.side_effects.value.startswith("none") and c.side_effects.status == "observed"


def test_evidence_counts_data_without_reading_it(support: Path) -> None:
    ev = discover(support).workloads[0].evidence
    values = [e.value for e in ev]
    assert any("no tests" in v for v in values)
    assert any("logs/" in v and "11 files" in v for v in values)


# --- what discovery must never do ---------------------------------------------------------

def test_the_answer_key_is_never_read(support: Path) -> None:
    shutil.copytree(SUPPORT / ".observatory", support / ".observatory",
                    ignore=shutil.ignore_patterns("runs"))
    inv = discover(support)
    assert not any(f.startswith(".observatory") for f in inv.files_read)
    assert inv.skipped["Observatory outputs and answer keys"] == [".observatory"]
    assert "dep-" not in inv.model_dump_json()


def test_secret_values_never_appear(support: Path, monkeypatch) -> None:
    monkeypatch.setenv("LOOKUP_MODEL", "runtime-secret-model")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-a-real-key")
    (support / ".env").write_text("OPENAI_API_KEY=sk-from-dotenv\n")
    out = discover(support).model_dump_json()
    assert "runtime-secret-model" not in out and "sk-" not in out


def test_nothing_is_run_or_written(tmp_path: Path) -> None:
    repo = make(tmp_path / "r", {"app/boom.py": (
        "from pathlib import Path\n"
        "Path(__file__).with_name('RAN').write_text('imported')\n"
        "raise SystemExit('discovery must not import this')\n")})
    before = sorted((p.relative_to(repo), p.stat().st_mtime_ns) for p in repo.rglob("*"))
    discover(repo)
    after = sorted((p.relative_to(repo), p.stat().st_mtime_ns) for p in repo.rglob("*"))
    assert before == after and not (repo / "app/RAN").exists()


def test_a_repo_without_model_calls_gets_an_honest_empty_result(tmp_path: Path) -> None:
    repo = make(tmp_path / "r", {"app/main.py": "def add(a, b):\n    return a + b\n"})
    inv = discover(repo)
    assert inv.workloads == [] and inv.possible == [] and inv.other_calls == []
    assert any("No supported model calls" in n for n in inv.notes)


def test_a_syntax_error_is_reported_not_fatal(tmp_path: Path) -> None:
    repo = make(tmp_path / "r", {"app/bad.py": "def broken(:\n"})
    assert any("app/bad.py" in n and "could not be parsed" in n for n in discover(repo).notes)


# --- tests, mocks and examples are not workloads ------------------------------------------

APP = '''import anthropic

client = anthropic.Anthropic()
PROMPT = "Summarize the ticket in one line."


def summarize(ticket: str) -> str:
    msg = client.messages.create(
        model="claude-sonnet-5-5",
        max_tokens=200,
        system=PROMPT,
        messages=[{"role": "user", "content": ticket}],
    )
    return msg.content[0].text
'''

TEST = '''from unittest.mock import MagicMock

from app.summarize import summarize


def test_summarize():
    fake = MagicMock()
    fake.messages.create.return_value = MagicMock()
    fake.messages.create(model="test", messages=[])
    assert summarize
'''


def test_a_mock_call_is_not_another_workload(tmp_path: Path) -> None:
    repo = make(tmp_path / "r", {"app/summarize.py": APP, "tests/test_summarize.py": TEST,
                                 "examples/demo.py": APP})
    inv = discover(repo)
    assert [(w.entry, w.call.kind) for w in inv.workloads] == [("summarize", "production")]
    assert {(c.path, c.kind) for c in inv.other_calls} == {
        ("tests/test_summarize.py", "test"), ("examples/demo.py", "example")}
    w = inv.workloads[0]
    assert (w.call.model.value, w.call.model.status) == ("claude-sonnet-5-5", "observed")
    assert w.call.provider.value == "Anthropic" and w.call.api == "messages.create"
    assert any("tests/test_summarize.py" in e.value and "summarize" in e.value
               for e in w.evidence)


# --- wrappers and dynamic calls -----------------------------------------------------------

LLM = '''from openai import OpenAI

client = OpenAI(max_retries=5)


def complete(messages, model="gpt-5-mini"):
    response = client.chat.completions.create(model=model, messages=messages)
    return response.choices[0].message.content
'''

TRIAGE = '''from app.llm import complete

TRIAGE = "Classify the ticket as billing, bug or other. Answer with one word."


def triage(ticket):
    return complete([{"role": "system", "content": TRIAGE},
                     {"role": "user", "content": ticket}])
'''

EXTRACT = '''from app.llm import complete

EXTRACT = "Return the order number in the email, or none."


def extract_order(email):
    answer = complete([{"role": "system", "content": EXTRACT},
                       {"role": "user", "content": email}], model="gpt-5-nano")
    return answer.strip()
'''


def test_a_shared_wrapper_gives_one_workload_per_caller(tmp_path: Path) -> None:
    repo = make(tmp_path / "r", {"app/llm.py": LLM, "app/triage.py": TRIAGE,
                                 "app/extract.py": EXTRACT})
    inv = discover(repo)
    by_entry = {w.entry: w for w in inv.workloads}
    assert set(by_entry) == {"triage", "extract_order"}
    t, e = by_entry["triage"], by_entry["extract_order"]
    assert t.via == ["complete"] and (t.call.path, t.call.line) == ("app/llm.py", 7)
    assert "TRIAGE" in t.call.prompt.value and "ticket" in t.call.inputs.value
    assert "EXTRACT" in e.call.prompt.value
    assert (t.call.model.value, t.call.model.status) == ("gpt-5-mini", "observed")
    assert (e.call.model.value, e.call.model.status) == ("gpt-5-nano", "observed")
    assert "max_retries=5" in t.call.retries.value and t.call.retries.status == "observed"


PRIVATE = '''from openai import OpenAI

client = OpenAI()
ASK = "Answer yes or no."


def _call(question):
    return client.chat.completions.create(
        model="gpt-5-mini",
        messages=[{"role": "system", "content": ASK}, {"role": "user", "content": question}])


def _ask(question):
    return _call(question)


def is_refund(question):
    return _ask(question).choices[0].message.content == "yes"
'''


def test_private_helpers_fold_into_their_one_caller(tmp_path: Path) -> None:
    inv = discover(make(tmp_path / "r", {"app/refund.py": PRIVATE}))
    assert [(w.entry, w.via) for w in inv.workloads] == [("is_refund", ["_ask", "_call"])]


DYNAMIC = '''def ask(client, prompt):
    return client.chat.completions.create(model="x", messages=[{"role": "user",
                                                                 "content": prompt}])


def call_any(client, method, **kwargs):
    return getattr(client, method)(**kwargs)
'''


def test_a_dynamic_wrapper_gets_a_bounded_uncertainty_statement(tmp_path: Path) -> None:
    inv = discover(make(tmp_path / "r", {"app/dyn.py": DYNAMIC}))
    assert inv.workloads == []
    whys = {p.line: p.why for p in inv.possible}
    assert set(whys) == {2}
    assert "parameter `client`" in whys[2] and "provider" in whys[2]


def test_env_reads_without_a_fallback_name_the_variable(tmp_path: Path) -> None:
    repo = make(tmp_path / "r", {"app/a.py": (
        "import os\nfrom openai import OpenAI\n\nclient = OpenAI()\n"
        "MODEL = os.environ['TRIAGE_MODEL']\n\n\n"
        "def run(x):\n"
        "    return client.chat.completions.create(model=MODEL, messages=[\n"
        "        {'role': 'user', 'content': x}])\n")})
    model = discover(repo).workloads[0].call.model
    assert model.status == "unknown" and "TRIAGE_MODEL" in (model.note or "")
    assert "app/a.py:5" in model.cite
    assert os.environ.get("TRIAGE_MODEL") is None or "TRIAGE_MODEL" not in model.value


def test_a_repo_with_only_example_calls_says_so(tmp_path: Path) -> None:
    inv = discover(make(tmp_path / "r", {"examples/demo.py": APP}))
    assert inv.workloads == [] and len(inv.other_calls) == 1
    assert any("No production model calls" in n and "1 call in tests, mocks or examples" in n
               for n in inv.notes)


# --- wrapped clients (tracing, instructor) and one name reused per function ------------------

WRAPPED = '''
def run(provider, user):
    if provider == "anthropic":
        return _anthropic(user)
    return _openai(user)


def _openai(user):
    from openai import OpenAI
    from agent.tracing import wrap_openai_client
    client = wrap_openai_client(OpenAI())
    resp = client.chat.completions.create(model="gpt-4.1",
                                          messages=[{"role": "user", "content": user}])
    return resp.choices[0].message.content


def _anthropic(user):
    import anthropic
    from agent.tracing import wrap_anthropic_client
    client = wrap_anthropic_client(anthropic.Anthropic())
    resp = client.messages.create(model="claude-sonnet-5", max_tokens=100,
                                  messages=[{"role": "user", "content": user}])
    return resp.content[0].text
'''


def test_a_client_wrapped_for_tracing_is_still_the_sdk_client(tmp_path: Path) -> None:
    repo = make(tmp_path / "r", {"agent/llm.py": WRAPPED, "agent/tracing.py": "def x(): pass\n"})
    inv = discover(repo)
    assert not inv.possible
    by_api = {w.call.api: w.call for w in inv.workloads}
    assert by_api["chat.completions.create"].provider.value == "OpenAI"
    assert by_api["messages.create"].provider.value == "Anthropic"


def test_each_function_uses_its_own_client(tmp_path: Path) -> None:
    repo = make(tmp_path / "r", {"agent/llm.py": WRAPPED})
    calls = {w.call.api: w.call for w in discover(repo).workloads}
    assert calls["chat.completions.create"].provider.cite == ["agent/llm.py:11"]
    assert calls["messages.create"].provider.cite == ["agent/llm.py:20"]


DEFAULTED = '''
import os
from openai import OpenAI

DEFAULT_MODELS = {"anthropic": "claude-sonnet-5", "openai": "gpt-4.1"}


def run(provider="openai", model=None):
    model = model or os.environ.get("ORBIT_MODEL") or DEFAULT_MODELS[provider]
    return _loop(model)


def _loop(model):
    client = OpenAI()
    return client.chat.completions.create(model=model, messages=[{"role": "user", "content": "hi"}])
'''


def test_a_model_chosen_by_an_or_chain_names_its_defaults_and_overrides(tmp_path: Path) -> None:
    repo = make(tmp_path / "r", {"app/llm.py": DEFAULTED})
    model = discover(repo).workloads[0].call.model
    assert model.status == "inferred"
    assert "gpt-4.1" in model.value and "claude-sonnet-5" in model.value
    assert "ORBIT_MODEL" in (model.note or "")
