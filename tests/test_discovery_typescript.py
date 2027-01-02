"""TypeScript discovery (M6.2): the receipts example, read with tree-sitter, never run."""

import json
import shutil
from pathlib import Path

import pytest

from observatory.discovery import discover, profile
from observatory.discovery.walk import walk

RECEIPTS = Path(__file__).parent.parent / "examples" / "receipts"


def make(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return root


@pytest.fixture
def receipts(tmp_path: Path) -> Path:
    repo = tmp_path / "receipts"
    shutil.copytree(RECEIPTS, repo)
    return repo


def test_walk_reads_typescript_and_counts_text_data(receipts: Path) -> None:
    (receipts / "requirements.txt").write_text("x\n")
    (receipts / "docs").mkdir()
    (receipts / "docs" / "requirements-dev.txt").write_text("x\n")
    w = walk(receipts)
    assert "src/extract.ts" in w.files and "test/extract.test.ts" in w.files
    assert w.data == {"test": 5}


def test_receipts_inventory_has_two_workloads(receipts: Path) -> None:
    inv = discover(receipts)
    assert [(w.entry, w.path, w.line) for w in inv.workloads] == [
        ("extractReceipt", "src/extract.ts", 9), ("draftReminder", "src/remind.ts", 5)]
    assert inv.workloads[0].name == "extract-receipt"
    assert inv.other_calls == [] and inv.possible == [] and inv.notes == []


def test_the_client_is_traced_across_files(receipts: Path) -> None:
    c = discover(receipts).workloads[0].call
    assert (c.path, c.line, c.function, c.kind) == ("src/extract.ts", 11, "extractReceipt",
                                                    "production")
    assert c.api == "messages.create"
    assert c.provider.value == "Anthropic" and c.provider.status == "observed"
    assert c.provider.cite == ["src/llm.ts:3"]


def test_an_env_override_keeps_the_model_unknown(receipts: Path) -> None:
    m = discover(receipts).workloads[0].call.model
    assert m.value == "claude-sonnet-4-5" and m.status == "unknown"
    assert m.note == "your code uses claude-sonnet-4-5 unless RECEIPT_MODEL is set"
    assert m.cite == ["src/extract.ts:12"]


def test_prompt_inputs_and_answer(receipts: Path) -> None:
    c = discover(receipts).workloads[0].call
    assert "system: fixed text SYSTEM" in c.prompt.value
    assert "user: built from text" in c.prompt.value
    assert "src/extract.ts:4-7" in c.prompt.cite and "src/extract.ts:15" in c.prompt.cite
    assert c.inputs.value == "text (parameter of extractReceipt)"
    assert c.response_format.value == "not set: free text"
    assert "parsed as JSON" in c.downstream.value and "returned" in c.downstream.value
    assert c.validation.status == "observed" and "Receipt.parse" in c.validation.value
    assert "src/extract.ts:20" in c.validation.cite


def test_a_retry_wrapper_and_client_option_are_retries(receipts: Path) -> None:
    r = discover(receipts).workloads[0].call.retries
    assert r.status == "observed" and "withRetry" in r.value and "maxRetries: 0" in r.value
    assert {"src/extract.ts:10", "src/llm.ts:3"} <= set(r.cite)


def test_free_text_workload(receipts: Path) -> None:
    c = discover(receipts).workloads[1].call
    assert c.provider.value == "OpenAI" and c.provider.cite == ["src/remind.ts:3"]
    assert c.api == "chat.completions.create"
    assert c.model.value == "gpt-5-mini" and c.model.status == "observed"
    assert "system: fixed text" in c.prompt.value
    assert "user: built from name, missing" in c.prompt.value
    assert "name (parameter of draftReminder)" in c.inputs.value


def test_evidence_names_the_test_file(receipts: Path) -> None:
    ev = [e.value for e in discover(receipts).workloads[0].evidence]
    assert "test/extract.test.ts references extractReceipt" in ev
    assert "test/ (5 files, not read)" in ev


def test_nothing_is_run_and_no_secret_or_answer_leaks(receipts: Path,
                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RECEIPT_MODEL", "runtime-secret-model")
    (receipts / ".env").write_text("ANTHROPIC_API_KEY=sk-ant-secret\n")
    before = sorted((str(p), p.stat().st_mtime_ns) for p in receipts.rglob("*"))
    text = discover(receipts).model_dump_json()
    assert "runtime-secret-model" not in text and "sk-ant" not in text
    assert "Blue Door" not in text and "18.4" not in text
    assert sorted((str(p), p.stat().st_mtime_ns) for p in receipts.rglob("*")) == before


# --- the profile ---------------------------------------------------------------------------

def test_receipts_profile(receipts: Path) -> None:
    p = profile(receipts, "extractReceipt")
    [c] = p.callers
    assert (c.path, c.line, c.function) == ("src/expenses.ts", 5, "fileExpense")
    assert c.passes.value == "text = receiptText"
    assert p.schema_.status == "observed" and p.schema_.cite == ["src/schema.ts:3-7"]
    assert p.schema_.value == ("Receipt: vendor: z.string(), amount: z.number().nullable(), "
                               "currency: z.string().length(3)")
    assert "fileExpense checks receipt.amount === null" in p.null_handling.value
    assert "src/expenses.ts:6" in p.null_handling.cite
    assert "nothing catches it" in p.on_bad_output.value
    assert "not JSON" in p.on_bad_output.value and "Receipt.parse" in p.on_bad_output.value
    assert p.fallback.value.startswith("none")
    assert "db.insert" in p.side_effects.value and "fileExpense" in p.side_effects.value
    assert {"src/expenses.ts:7", "src/expenses.ts:10"} <= set(p.side_effects.cite)
    assert any("RECEIPT_MODEL" in u for u in p.unknowns)
    assert json.loads(p.model_dump_json(by_alias=True))["schema"]["status"] == "observed"


# --- other shapes --------------------------------------------------------------------------

def test_tests_and_mocks_are_not_workloads(tmp_path: Path) -> None:
    root = make(tmp_path / "r", {
        "src/a.ts": ('import OpenAI from "openai";\nconst c = new OpenAI();\n'
                     'export async function ask(q: string) {\n'
                     '  const r = await c.responses.create({ model: "gpt-5", input: q });\n'
                     '  return r.output_text;\n}\n'),
        "src/a.test.ts": ('import OpenAI from "openai";\nconst c = new OpenAI();\n'
                          'test("x", async () => {\n'
                          '  await c.responses.create({ model: "gpt-5", input: "hi" });\n});\n'),
    })
    inv = discover(root)
    assert [w.entry for w in inv.workloads] == ["ask"]
    assert inv.workloads[0].call.api == "responses.create"
    assert [(c.path, c.kind) for c in inv.other_calls] == [("src/a.test.ts", "test")]


def test_vercel_ai_sdk_and_a_client_parameter(tmp_path: Path) -> None:
    root = make(tmp_path / "r", {
        "src/tag.ts": ('import { generateText } from "ai";\n'
                       'import { openai } from "@ai-sdk/openai";\n'
                       'export async function tag(text: string) {\n'
                       '  const { text: out } = await generateText({\n'
                       '    model: openai("gpt-5-mini"),\n'
                       '    prompt: `Tag: ${text}`,\n  });\n  return out;\n}\n'),
        "src/any.ts": ('export async function ask(client: any, q: string) {\n'
                       '  return client.chat.completions.create({ model: "m", messages: [] });\n'
                       '}\n'),
    })
    inv = discover(root)
    [w] = inv.workloads
    assert (w.entry, w.call.api, w.call.provider.value) == ("tag", "generateText", "OpenAI")
    assert w.call.model.value == "gpt-5-mini" and w.call.model.status == "observed"
    [p] = inv.possible
    assert (p.path, p.line) == ("src/any.ts", 2) and "parameter `client`" in p.why


def test_a_javascript_file_is_read(tmp_path: Path) -> None:
    root = make(tmp_path / "r", {
        "lib/sum.mjs": ('import Anthropic from "@anthropic-ai/sdk";\n'
                        'const anthropic = new Anthropic();\n'
                        'export async function summarize(doc) {\n'
                        '  const m = await anthropic.messages.create({\n'
                        '    model: process.env.SUM_MODEL, max_tokens: 300,\n'
                        '    messages: [{ role: "user", content: doc }] });\n'
                        '  return m.content[0].text;\n}\n'),
    })
    [w] = discover(root).workloads
    assert w.entry == "summarize" and w.call.model.status == "unknown"
    assert "SUM_MODEL" in (w.call.model.note or "")
