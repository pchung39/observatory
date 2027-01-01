"""Apps often send every model call through one shared function. The jobs are its callers."""

from pathlib import Path

import pytest

from observatory.discovery import discover
from observatory.web import workspace as ws

OPENAI = "from openai import OpenAI\nclient = OpenAI()\n"
SEND = "client.chat.completions.create(model='gpt-5', messages={})"
LISTS = ('[{"role": "user", "content": "Title: " + t}]',
         '[{"role": "user", "content": "Sum: " + t}]')
TEXTS = ('"Title: " + t', '"Sum: " + t')

PYTHON = {
    "straight through": (f"def ask(messages):\n    return {SEND.format('messages')}\n", LISTS),
    "text put in a message": (
        "def ask(prompt):\n    return " + SEND.format('[{"role": "user", "content": prompt}]'),
        TEXTS),
    "messages added to": (
        'def ask(messages):\n    full = [{"role": "system", "content": "Be brief"}] + messages\n'
        f"    return {SEND.format('full')}\n", LISTS),
    "two shared functions": (
        f"def send(messages):\n    return {SEND.format('messages')}\n"
        "def ask(messages):\n    return send(messages)\n", LISTS),
    "settings in a dict": (
        "def ask(messages):\n    kw = dict(model='gpt-5', messages=messages)\n"
        "    return client.chat.completions.create(**kw)\n", LISTS),
}


def make(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    return root


def app(call: str, prompts: tuple[str, str], load: str) -> str:
    return (f"{load}\ndef write_title(t):\n    return {call}({prompts[0]})\n"
            f"def summarize(t):\n    return {call}({prompts[1]})\n")


def jobs(root: Path) -> list[str]:
    return sorted(w.entry for w in discover(root).workloads)


@pytest.mark.parametrize("kind", PYTHON)
def test_each_job_is_listed_with_its_own_prompt(tmp_path: Path, kind: str) -> None:
    shared, prompts = PYTHON[kind]
    make(tmp_path, {"llm.py": OPENAI + shared,
                    "app.py": app("ask", prompts, "from llm import ask")})
    calls = {c["id"]: c for c in ws.scan(tmp_path)["calls"]}
    assert set(calls) == {"write-title", "summarize"}
    title = calls["write-title"]
    assert title["request"]["copied"] and title["request"]["user"] == "Title: {t}"
    assert title["request"]["system"] == ("Be brief" if kind == "messages added to" else None)
    assert title["snippet"]["path"] == "app.py"  # where the job asks, not the shared function


@pytest.mark.parametrize(("load", "call", "extra"), [
    ("from llm import llm", "llm.ask", ""),
    ("from llm import LLM\nllm = LLM()", "llm.ask", ""),
    ("from llm import make", "make().ask", "def make() -> LLM:\n    return LLM()\n"),
])
def test_a_method_of_a_class_is_followed(tmp_path: Path, load: str, call: str, extra: str) -> None:
    body = f"class LLM:\n    def ask(self, messages):\n        return {SEND.format('messages')}\n"
    make(tmp_path, {"llm.py": OPENAI + body + "llm = LLM()\n" + extra,
                    "app.py": app(call, LISTS, load)})
    assert jobs(tmp_path) == ["summarize", "write_title"]


def test_code_under_src_and_names_passed_on_by_a_package_are_followed(tmp_path: Path) -> None:
    make(tmp_path, {
        "src/shop/llm/__init__.py": "from .client import ask\n",
        "src/shop/llm/client.py": OPENAI + PYTHON["straight through"][0],
        "src/shop/app.py": app("ask", LISTS, "from shop.llm import ask")})
    assert jobs(tmp_path) == ["summarize", "write_title"]


# --- not too far ------------------------------------------------------------------------------

def test_a_function_with_its_own_instructions_is_the_job(tmp_path: Path) -> None:
    job = "def find_order(email):\n    return " + SEND.format(
        '[{"role": "system", "content": "Return the order number in this email."},'
        ' {"role": "user", "content": email}]')
    use = "from llm import find_order\ndef a(x):\n    return find_order(x)\n" \
          "def b(x):\n    return find_order(x.body)\n"
    assert jobs(make(tmp_path, {"llm.py": OPENAI + job, "app.py": use})) == ["find_order"]


def test_callers_that_only_hand_over_data_are_not_jobs(tmp_path: Path) -> None:
    use = "from llm import ask\ndef a(x):\n    return ask(x)\ndef b(x):\n    return ask(x.body)\n"
    shared = PYTHON["text put in a message"][0]
    assert jobs(make(tmp_path, {"llm.py": OPENAI + shared, "app.py": use})) == ["ask"]


def test_words_in_a_database_query_are_not_instructions(tmp_path: Path) -> None:
    job = "def rank(rows):\n    return " + SEND.format(
        '[{"role": "system", "content": "Put the best match first."},'
        ' {"role": "user", "content": str(rows)}]')
    use = "from llm import rank\nfrom db import db\n" + "".join(
        f"def {n}():\n    return rank(db.execute('select every open order from the {n} table'))\n"
        for n in ("new", "old"))
    assert jobs(make(tmp_path, {"llm.py": OPENAI + job, "app.py": use})) == ["rank"]


def test_general_instructions_do_not_hide_the_jobs(tmp_path: Path) -> None:
    shared = "def ask(prompt):\n    return " + SEND.format(
        '[{"role": "system", "content": "You are a helpful and careful assistant."},'
        ' {"role": "user", "content": prompt}]')
    prompts = ('f"Write one short title for this text: {t}"', 'f"Summarize this in two lines: {t}"')
    make(tmp_path, {"llm.py": OPENAI + shared,
                    "app.py": app("ask", prompts, "from llm import ask")})
    assert jobs(tmp_path) == ["summarize", "write_title"]


# --- once per job, and honest when it cannot tell -----------------------------------------------

def test_a_job_that_can_go_to_two_providers_is_listed_once(tmp_path: Path) -> None:
    llm = ("from openai import OpenAI\nimport anthropic\nclient = OpenAI()\n"
           "claude = anthropic.Anthropic()\n"
           "def ask(messages, where):\n    if where == 'claude':\n"
           "        return claude.messages.create(model='claude-sonnet-5', max_tokens=9,"
           " messages=messages)\n"
           f"    return {SEND.format('messages')}\n")
    use = app("ask", (LISTS[0] + ", t.where", LISTS[1] + ", t.where"), "from llm import ask")
    inv = discover(make(tmp_path, {"llm.py": llm, "app.py": use}))
    assert sorted(w.entry for w in inv.workloads) == ["summarize", "write_title"]
    provider = inv.workloads[0].call.provider
    assert provider.status == "inferred"
    assert "the app can also send this to" in (provider.note or "")


def test_a_second_try_in_an_except_is_the_same_job(tmp_path: Path) -> None:
    use = ("from llm import ask\ndef write_title(t):\n    try:\n"
           f"        return ask({LISTS[0]})\n"
           f"    except Exception:\n        return ask({LISTS[0]})\n")
    make(tmp_path, {"llm.py": OPENAI + PYTHON["straight through"][0], "app.py": use})
    assert jobs(tmp_path) == ["write_title"]


def test_one_function_with_two_jobs_gives_two_ids(tmp_path: Path) -> None:
    use = (f"from llm import ask\ndef both(t):\n    a = ask({LISTS[0]})\n"
           f"    return a, ask({LISTS[1]})\n")
    make(tmp_path, {"llm.py": OPENAI + PYTHON["straight through"][0], "app.py": use})
    calls = ws.scan(tmp_path)["calls"]
    assert len({c["id"] for c in calls}) == 2
    assert {c["request"]["user"] for c in calls} == {"Title: {t}", "Sum: {t}"}


@pytest.mark.parametrize(("use", "places"), [
    ("def a(llm):\n    return llm.ask('Write a short title')\n"
     "def b(llm):\n    return llm.ask('Say it in two lines')\n", 2),
    ("from llm import LLM\nrun(LLM().ask)\n", 0),
])
def test_it_says_so_when_it_cannot_find_the_jobs(tmp_path: Path, use: str, places: int) -> None:
    shared = f"class LLM:\n    def ask(self, messages):\n        return {SEND.format('messages')}\n"
    (w,) = discover(make(tmp_path, {"llm.py": OPENAI + shared, "app.py": use})).workloads
    assert (w.entry, w.passes_on, w.maybe_used) == ("ask", True, places)


def test_messages_that_cannot_be_read_are_never_called_copied(tmp_path: Path) -> None:
    job = ("from history import past\ndef chat(q):\n"
           '    full = [{"role": "system", "content": "Be brief"}] + past(q)\n'
           f"    return {SEND.format('full')}\n")
    (call,) = ws.scan(make(tmp_path, {"llm.py": OPENAI + job}))["calls"]
    assert call["request"]["copied"] is False and "past(q)" in str(call["request"]["not_copied"])


# --- TypeScript -------------------------------------------------------------------------------

TS = 'import OpenAI from "openai";\nconst client = new OpenAI();\n'
TS_SEND = "client.chat.completions.create({ model: 'gpt-5', messages: %s })"
TS_LISTS = ('[{ role: "user", content: `Title: ${t}` }]',
            '[{ role: "user", content: `Sum: ${t}` }]')
TYPESCRIPT = {
    "straight through": (
        "export async function ask(messages: any) { return " + TS_SEND % "messages" + " }",
        "ask", TS_LISTS),
    "options in an object": (
        "export async function ask({ prompt }: { prompt: string }) { return "
        + TS_SEND % '[{ role: "user", content: prompt }]' + " }",
        "ask", ("{ prompt: `Title: ${t}` }", "{ prompt: `Sum: ${t}` }")),
    "messages added to": (
        "export const ask = async (messages: any[]) => { const full = [{ role: 'system', "
        "content: 'Be brief' }, ...messages]; return " + TS_SEND % "full" + " }", "ask", TS_LISTS),
    "two shared functions": (
        "async function send(messages: any) { return " + TS_SEND % "messages" + " }\n"
        "export async function ask(messages: any) { return send(messages) }", "ask", TS_LISTS),
    "a class": (
        "class LLM { async ask(messages: any) { return " + TS_SEND % "messages" + " } }\n"
        "export const llm = new LLM();", "llm.ask", TS_LISTS),
}


@pytest.mark.parametrize("load", ["./lib/llm", "@/lib/llm", "./lib"])
@pytest.mark.parametrize("kind", TYPESCRIPT)
def test_typescript_jobs_are_followed_too(tmp_path: Path, kind: str, load: str) -> None:
    shared, call, (title, summary) = TYPESCRIPT[kind]
    name = call.split(".")[0]
    make(tmp_path, {
        "lib/llm.ts": TS + shared, "lib/index.ts": 'export * from "./llm";\n',
        "app.ts": f'import {{ {name} }} from "{load}";\n'
                  f"export async function writeTitle(t: string) {{ return {call}({title}) }}\n"
                  f"export async function summarize(t: string) {{ return {call}({summary}) }}\n"})
    assert jobs(tmp_path) == ["summarize", "writeTitle"]


def test_a_typescript_function_with_its_own_instructions_is_the_job(tmp_path: Path) -> None:
    job = "export async function findOrder(email: string) { return " + TS_SEND % (
        '[{ role: "system", content: "Return the order number in this email." }, '
        '{ role: "user", content: email }]') + " }"
    use = ('import { findOrder } from "./llm";\n'
           "export const a = (x: string) => findOrder(x);\n"
           "export const b = (x: any) => findOrder(x.body);\n")
    assert jobs(make(tmp_path, {"llm.ts": TS + job, "app.ts": use})) == ["findOrder"]
