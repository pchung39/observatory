"""What the local app does for each step, on a project folder. The API layer only calls these.

1. open: a local folder, a GitHub URL cloned to ~/.observatory/repos, or an example
2. scan: deterministic discovery of model calls and the harness around each one
3. tests: drafted by a model through OpenRouter (after the user approves what is sent) or
   started blank, then edited and approved by the user, saved under <project>/.observatory/
4. models: three open-weight picks from the live catalog, plus the current model
5. run and assess: every approved test on every model, graded by fixed rules
"""

import ast
import json
import os
import re
import shutil
import subprocess
import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import yaml
from jsonschema import Draft202012Validator

from observatory.catalog.merge import load_licenses, load_patches, resolve, staleness
from observatory.catalog.sync import catalog_client, load_snapshot, sync, write_snapshot
from observatory.contracts import Case, RequestTemplate, Run, load_project
from observatory.contracts.catalog import Catalog
from observatory.contracts.tools import tool_inputs
from observatory.contracts.workload import Priority
from observatory.discovery import discover
from observatory.discovery.harness import build
from observatory.discovery.request import Request, read_request
from observatory.discovery.scan import frames
from observatory.discovery.scan import scan as raw_scan
from observatory.plan import build_plan, load_plan, rest_of
from observatory.report.terminal import as_run, tryout_of, why_out
from observatory.runner.run import go_on, new_run_id, resume_run, run_plan
from observatory.runner.store import Store
from observatory.selection.deploy import OPENROUTER_BASE, OPENROUTER_KEY_ENV, deployment_for
from observatory.selection.eligibility import Eligibility, eligible
from observatory.selection.picks import Pick, add, best_host, choose
from observatory.selection.profile import Profile
from observatory.selection.profile import profile as selection_profile
from observatory.selection.sizes import family, label, siblings, size
from observatory.selection.tryout import FINALISTS, TESTS, telling
from observatory.web import demo, story

HOME = Path.home() / ".observatory"  # what Observatory keeps outside your projects
EXAMPLES = Path(__file__).resolve().parents[3] / "examples"
EXAMPLE_ABOUT = {"receipts": "Reads receipts for expenses",
                 "support-logs": "Finds an ID in support logs"}
LINK = re.compile(r"^(https?://|git@|(www\.)?github\.com/)", re.I)
GITHUB = re.compile(r"^(https://github\.com/|git@github\.com:)[\w.-]+/[\w.-]+?(\.git)?/?$")


class WorkspaceError(Exception):
    pass


# 1. open --------------------------------------------------------------------------------------

def obs_dir(root: Path) -> Path:
    """Where Observatory keeps its files in a project: apart from real ones in demo mode."""
    return root / (demo.FOLDER if demo.on() else ".observatory")


def examples() -> list[dict]:
    """The example projects that came with Observatory, if this copy has them."""
    return [{"name": name, "about": about, "source": f"example:{name}"}
            for name, about in EXAMPLE_ABOUT.items() if (EXAMPLES / name).is_dir()]


def _open_example(name: str) -> Path:
    """A copy to work in, made once: the example in the repo stays as it is."""
    if name not in {e["name"] for e in examples()}:
        raise WorkspaceError(f"no example called {name!r}")
    dest = HOME / "examples" / name
    if not dest.exists():
        shutil.copytree(EXAMPLES / name, dest, ignore=shutil.ignore_patterns(".observatory*"))
    return dest


def full_link(source: str) -> str:
    """A GitHub link as git needs it, however it was written: github.com/org/repo works too."""
    return re.sub(r"^(https?://)?(www\.)?github\.com/", "https://github.com/", source.strip(),
                  flags=re.I)


def open_source(source: str) -> Path:
    """A local folder as it is, a GitHub repo cloned (shallow) once and reused, or an example."""
    source = full_link(source)
    if source.startswith("example:"):
        return _open_example(source.removeprefix("example:"))
    if GITHUB.match(source):
        if demo.on():
            raise WorkspaceError("demo mode never uses the network: open a local folder")
        name = source.rstrip("/").removesuffix(".git").split("/")[-1].split(":")[-1]
        dest = HOME / "repos" / name
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            r = subprocess.run(["git", "clone", "--depth", "1", source, str(dest)],
                               capture_output=True, text=True, timeout=300)
            if r.returncode != 0:
                raise WorkspaceError(f"git clone failed: {r.stderr.strip()[-300:]}")
        return dest
    if LINK.match(source):
        raise WorkspaceError("Observatory opens GitHub repos, with a link like github.com/org/repo")
    path = Path(source).expanduser().resolve()
    if not path.is_dir():
        raise WorkspaceError(f"There is no folder at {source}")
    return path


# 2. scan --------------------------------------------------------------------------------------

def _where(w) -> tuple:
    """What tells two calls apart: entries can share a name, and callers can share a wrapper."""
    return (w.path, w.line, w.entry, w.call.path, w.call.line, w.asked,
            tuple(w.call.prompt.cite))


def _harnesses(root: Path) -> dict[tuple, dict]:
    """What surrounds every call: its harness, where the app asks for it, and its tools."""
    s = raw_scan(root)
    out = {}
    for e in s.entries:
        w = e.workload
        out[_where(w)] = {"harness": build(s, e).model_dump(by_alias=True),
                          "site": e.site,
                          "request": read_request(e.found.call, frames(e.chain), s.modules,
                                                  s.root).model_dump(),
                          "tools": any(kw.arg in ("tools", "functions")
                                       for kw in e.found.call.keywords)}
    if s.ts is not None:
        from observatory.discovery import harness_ts
        for e in s.ts.entries:
            w = e.workload
            out[_where(w)] = {"harness": harness_ts.build(
                str(s.root), s.ts, e).model_dump(by_alias=True),
                "site": e.site, "tools": False,
                "request": _unread("prompts in TypeScript and JavaScript")}
    return out


def _unread(what: str) -> dict:
    return Request(copied=False, tools_unread=what, not_copied=[
        f"the prompt: Observatory cannot copy {what} yet"]).model_dump()


def _call_ids(workloads: list) -> list[str]:
    """A short id per call, unique in the repo: the entry name, then its provider or line."""
    ids = []
    for w in workloads:
        same = [x for x in workloads if x.name == w.name]
        if len(same) == 1:
            ids.append(w.name)
            continue
        provider = re.sub(r"[^a-z0-9]+", "-", w.call.provider.value.lower()).strip("-")
        clash = [x for x in same if x.call.provider.value == w.call.provider.value]
        line = w.call.line
        if w.asked and sum(x.call.line == line for x in clash) > 1:  # asks one function twice
            line = int(w.asked.rpartition(":")[2])
        ids.append(f"{w.name}-{provider}" if len(clash) == 1 else f"{w.name}-{line}")
    return [f"{x}-{ids[:i].count(x) + 1}" if x in ids[:i] else x for i, x in enumerate(ids)]


def _agent_loop(root: Path, w) -> str | None:
    """Why a call looks like a multi-turn agent loop with tools, if it does."""
    text = w.call.response_format.value + " " + w.call.prompt.value
    if "tools=" not in text and "tools" not in w.call.response_format.value:
        return None
    try:
        tree = ast.parse((root / w.call.path).read_text(errors="replace"))
    except SyntaxError:
        return "it passes tools to the model"
    for node in ast.walk(tree):
        if isinstance(node, (ast.For, ast.While)) and any(
                getattr(n, "lineno", 0) == w.call.line for n in ast.walk(node)):
            return (f"it passes tools and calls the model inside a loop "
                    f"({w.call.path}:{node.lineno}), so one test checks one step, "
                    "not the whole run")
    return "it passes tools to the model, so the answer may be a tool call"


def _tools_blocked(path: str, request: dict) -> str | None:
    """Why a call that gives the model tools cannot be tested, if it cannot. Without the same
    tools, no other model could be compared fairly."""
    if request.get("tools"):
        return None
    if not path.endswith(".py"):
        return "it gives the model tools, and tools in TypeScript and JavaScript can't be read yet"
    why = request.get("tools_unread")
    return f"it gives the model tools that can't be read from the code: {why}" if why else None


def _call(root: Path, call_id: str) -> dict:
    """One scanned call that tests can be written for, or a plain refusal."""
    scanned = {c["id"]: c for c in scan(root)["calls"]}
    if call_id not in scanned:
        raise WorkspaceError(f"no call with id {call_id}")
    if scanned[call_id]["unsupported"]:
        raise WorkspaceError(f"{call_id} is not supported yet: {scanned[call_id]['unsupported']}")
    return scanned[call_id]


def scan(root: Path) -> dict:
    """Every model call the code shows, with its harness. Reads source only; runs nothing."""
    inv = discover(root)
    around = _harnesses(root)
    calls = []
    for cid, w in zip(_call_ids(inv.workloads), inv.workloads, strict=True):
        near = around.get(_where(w)) or {"harness": None, "tools": False,
                                         "site": (w.call.path, w.call.line),
                                         "request": _unread("this prompt")}
        agent = _agent_loop(root, w)
        tools = bool(agent) or near["tools"]
        blocked = _tools_blocked(w.call.path, near["request"]) if tools else None
        site = w.call.model_dump()
        returns = story.kind(site, near["harness"], near["request"], tools)
        calls.append({"id": cid, "workload": w.model_dump(), "harness": near["harness"],
                      "agent": agent, "unsupported": blocked, "kind": returns,
                      "steps": story.steps(site, near["harness"], near["request"], returns),
                      "request": near["request"], "snippet": _snippet(root, *near["site"])})
    return {"root": str(root), "files_read": len(inv.files_read), "calls": calls,
            "other_calls": [c.model_dump() for c in inv.other_calls],
            "possible": [p.model_dump() for p in inv.possible], "notes": inv.notes,
            "data": inv.data, "project": project_state(root)}


def _snippet(root: Path, rel: str, line: int, before: int = 12, after: int = 18) -> dict:
    lines = (root / rel).read_text(errors="replace").splitlines()
    start = max(1, line - before)
    return {"path": rel, "start": start, "focus": line,
            "lines": lines[start - 1: line + after]}


def project_state(root: Path) -> dict | None:
    """What is already saved under .observatory/, if anything."""
    obs = obs_dir(root)
    if not (obs / "workloads.yaml").exists():
        return None
    try:
        p = load_project(obs)
    except Exception as e:  # noqa: BLE001 - shown to the user as is
        return {"error": str(e)}
    return {"workloads": [w.model_dump(mode="json") for w in p.workloads],
            "deployments": [d.model_dump(mode="json") for d in p.deployments],
            "cases": {k: [c.model_dump(mode="json", by_alias=True) for c in v.cases]
                      for k, v in p.cases.items()}}


# 3. tests -------------------------------------------------------------------------------------

DRAFTER = "mistralai/mistral-5-nano"  # used until the user chooses another
DRAFT_CONTEXT = 100_000  # the least a model must take in: the code, and the answer beside it
DRAFT_LIMIT = 32_000  # it always thinks first, and thinking uses the same limit as the answer
DRAFT_SYSTEM = """You design test cases for one AI call in a developer's app, to find out whether \
a cheaper open-weight model can do the same job as the frontier model it uses now.

You get the code around the call and what static analysis found. Return JSON only:
{
  "summary": "one sentence: what the call does, in the developer's terms",
  "system": "the system prompt, copied from the code (empty if none)",
  "user": "the user message template, with {placeholders} for the inputs",
  "inputs": ["placeholder names"],
  "json_output": true or false,
  "critical": ["mistakes that must never happen, as short snake_case names"],
  "cases": [
    {"id": "short-kebab-id", "tags": ["edge-case"], "why": "what this tests and why it matters",
     "input": {"placeholder": "value"},
     "expect": {"name_of_a_field": "expected value"} for JSON answers, or {"contains": "text"},
     "critical": false}
  ]
}
Give each case one tag, its kind: "common-path" (what the app sees most days), "edge-case" \
(unusual but valid), "ambiguous" (can be read two ways, or something is missing) or \
"adversarial" (tempts or tricks the model into a wrong answer).
Write exactly the number of cases asked for: the common path, edge cases, inputs that tempt a
plausible wrong answer, missing or ambiguous information, and the mistakes in "critical".
Expected answers must follow from the input alone. Prefer realistic inputs. A "contains" check
must name something only a correct answer would include (a specific value, id or conclusion),
never a generic word such as the name of the format.

Check a value only when every correct model has to give exactly that value:
- The model being tested sees only the request, never the rest of the code. If the request does \
not say which words a field may use, two correct models can word it differently. Leave that field \
out of "expect" and check the others, even when a comment or a type in the code lists the words.
- Copy names and ids from the input exactly as they are written, capitals and punctuation included.
- If the rules allow two answers for an input, change the input until they allow only one.
- Use only the fields and tools of this call, even when the same file holds others."""

DRAFT_TOOLS = """

This call gives the model tools, so its reply may be a tool call. Every test checks only the \
model's first reply to the input. No tool has run yet, so never expect a call that needs the \
result of another one. Give every case a "calls" object instead of "expect":
  "calls": {"must": {"name": "tool_name", "arguments": {"argument": "value"}}, "never": []}
    when the model has to call a tool. List only the arguments whose exact value follows from \
the input. Leave out free text such as a reason or a search query, which can be right in many ways.
  "calls": {"never": ["tool_name"]} when calling that tool would be a mistake.
  "calls": {"none": true} when it should answer or ask back without a tool. Only here, add
    "expect": {"contains": "text"} if the answer must name something specific.
Use only the tools and argument names given. Cover the right tool with the right arguments, a \
tool that must not be used yet, a similar tool that is the wrong one, and an input with \
something missing."""

DRAFT_COUNT = 10
OUTPUT_CAP = 4096  # room for models that reason before answering; 512 cut most of them off
# Labs whose own API can be called directly, keyed by their OpenRouter id prefix. Anthropic has
# its own request format; every other lab here accepts OpenAI-style chat completions, so only
# the address and the key differ. Addresses are from each lab's API docs.
LABS: dict[str, tuple[str, str, str, str]] = {  # id: (name, adapter, base_url, key env)
    "anthropic": ("Anthropic", "anthropic", "https://api.anthropic.com", "ANTHROPIC_API_KEY"),
    "openai": ("OpenAI", "openai_compat", "https://api.openai.com/v1", "OPENAI_API_KEY"),
    "google": ("Google", "openai_compat",
               "https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY"),
    "deepseek": ("DeepSeek", "openai_compat", "https://api.deepseek.com", "DEEPSEEK_API_KEY"),
    "x-ai": ("xAI", "openai_compat", "https://api.x.ai/v1", "XAI_API_KEY"),
    "mistralai": ("Mistral", "openai_compat", "https://api.mistral.ai/v1", "MISTRAL_API_KEY"),
    "moonshotai": ("Moonshot AI", "openai_compat", "https://api.moonshot.ai/v1",
                   "MOONSHOT_API_KEY"),
    "z-ai": ("Z.ai", "openai_compat", "https://api.z.ai/api/paas/v4", "ZAI_API_KEY"),
    "qwen": ("Alibaba Cloud", "openai_compat",
             "https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "DASHSCOPE_API_KEY"),
    "cohere": ("Cohere", "openai_compat", "https://api.cohere.ai/compatibility/v1",
               "COHERE_API_KEY"),
}
KEY_ENVS = ("OPENROUTER_API_KEY", *dict.fromkeys(lab[3] for lab in LABS.values()))


def labs() -> list[dict]:
    """The labs that can be called directly: names, addresses and key names, never key values."""
    return [{"id": k, "name": n, "base_url": b, "key_env": e} for k, (n, _, b, e) in LABS.items()]


def keys() -> dict[str, bool]:
    """Which API keys are set in the shell that started Observatory. Never their values."""
    if demo.on():
        return dict.fromkeys(KEY_ENVS, True)  # nothing is called, so no key is needed
    return {k: bool(os.environ.get(k)) for k in KEY_ENVS}


def draft_preview(root: Path, call_id: str, drafter: str = DRAFTER) -> dict:
    """Exactly what drafting would send, so the user can approve it first."""
    return draft_request(root, call_id, drafter=drafter)


def _can_draft(m: dict) -> bool:
    """Whether a model on OpenRouter's list can return a whole draft: as JSON, with room for the
    thinking and the answer beside the code it reads. Batch copies answer hours later, free ones
    tend to keep what they are sent, a "~" name can point to another model tomorrow, and one with
    an end date is on its way out."""
    room = (m.get("top_provider") or {}).get("max_completion_tokens")
    context = m.get("context_length") or 0
    return (not re.search(r"^~|:", m["id"]) and not m.get("expiration_date")
            and ((m.get("architecture") or {}).get("output_modalities") or ["text"]) == ["text"]
            and "response_format" in (m.get("supported_parameters") or [])
            and context >= DRAFT_CONTEXT and (room or context) >= DRAFT_LIMIT)


def _check_drafter(drafter: str) -> None:
    """Refuse a model that cannot write tests before any code is sent to it."""
    if drafter == DRAFTER:
        return
    try:
        listed = frontier_models()
    except httpx.HTTPError:
        return  # the list is down; OpenRouter still refuses a model that can't take the settings
    if not any(m["model"] == drafter and m["can_draft"] for m in listed):
        raise WorkspaceError(f"{drafter} can't write tests: it is no longer listed or is being "
                             "retired, can't return JSON, or has too little room. "
                             "Choose another model.")


def draft_request(root: Path, call_id: str, count: int = DRAFT_COUNT,
                  avoid: list[str] | None = None, drafter: str = DRAFTER) -> dict:
    """The drafting request for `count` tests, steering clear of tests that already exist."""
    c = _call(root, call_id)
    real = c["request"]
    files = sorted({c["workload"]["path"], c["workload"]["call"]["path"], *real["files"]})
    code = "\n\n".join(f"# file: {f}\n{(root / f).read_text(errors='replace')[:20000]}"
                       for f in files)
    facts = {"call": c["workload"], "harness": c["harness"]}
    ask = f"Write {count} tests."
    if avoid:
        ask += (" These tests already exist; cover different situations and do not reuse "
                f"their ids: {', '.join(avoid)}.")
    if real["copied"]:
        sent = {k: real[k] for k in ("system", "user", "inputs", "json_output")}
        sent |= {"tools": real["tools"]} if real.get("tools") else {}
        ask += ("\n\nThe request the app really sends is below. Copy its system and user text as "
                f"they are, and give every case exactly these inputs: {', '.join(real['inputs'])}. "
                f"Take the expected answers from its rules.\n{json.dumps(sent, indent=1)}")
    elif real.get("tools"):
        ask += f"\n\nThe tools the app gives the model:\n{json.dumps(real['tools'], indent=1)}"
    system = DRAFT_SYSTEM + (DRAFT_TOOLS if real.get("tools") else "")
    user = (f"{ask}\n\nStatic analysis:\n{json.dumps(facts, indent=1)[:12000]}"
            f"\n\nCode:\n{code}")
    return {"model": "made up locally (demo mode)" if demo.on() else drafter,
            "destination": "nowhere: demo mode" if demo.on() else "openrouter.ai", "files": files,
            # The drafter reads the user's code, so only hosts that do not collect it may answer,
            # and only ones that honour every setting here.
            "settings": {"model": drafter, "max_tokens": DRAFT_LIMIT,
                         "response_format": {"type": "json_object"},
                         "provider": {"require_parameters": True, "data_collection": "deny"}},
            "characters": len(system) + len(user),
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}]}


def _key() -> str:
    key = os.environ.get(OPENROUTER_KEY_ENV)
    if not key:
        raise WorkspaceError(f"set {OPENROUTER_KEY_ENV} in the shell that starts Observatory")
    return key


def draft_tests(root: Path, call_id: str, count: int = DRAFT_COUNT,
                avoid: list[str] | None = None, drafter: str = DRAFTER) -> dict:
    if demo.on():
        call = _call(root, call_id)
        return _with_request(demo.draft(call, count, avoid or []), call)
    _check_drafter(drafter)
    preview = draft_request(root, call_id, count, avoid, drafter)
    try:
        r = httpx.post(f"{OPENROUTER_BASE}/chat/completions", timeout=300,
                       headers={"authorization": f"Bearer {_key()}"},
                       json=preview["settings"] | {"messages": preview["messages"]})
    except httpx.HTTPError as e:
        raise WorkspaceError(f"the drafting model did not answer ({type(e).__name__}). "
                             "Try again, or write your own tests.") from e
    draft = _read_draft(r)
    for c in draft["cases"]:
        c["drafted_by"] = drafter
    return _with_request(draft, _call(root, call_id))


def _read_draft(r: httpx.Response) -> dict:
    """The draft in a reply, or a plain reason why there is none. A test missing something is
    kept, so the user sees it and can finish it."""
    try:
        body = r.json()
    except ValueError:
        body = {}
    choices = body.get("choices") or []
    if r.status_code != 200 or not choices:  # OpenRouter also sends errors with a 200
        why = (body.get("error") or {}).get("message") or r.text[:300]
        if r.status_code == 404:
            why += (". OpenRouter has no host that can run this model without collecting your "
                    "code. Choose another model.")
        raise WorkspaceError(f"drafting failed: HTTP {r.status_code} {why}")
    if choices[0].get("finish_reason") == "length":
        raise WorkspaceError(f"the drafting model ran out of room ({DRAFT_LIMIT:,} tokens) before "
                             "it finished. Try again, or choose another model.")
    text = choices[0]["message"].get("content") or ""
    if not text.strip():
        raise WorkspaceError("the drafting model sent an empty answer. Try again.")
    match = re.search(r"\{.*\}", text, re.S)
    try:
        draft = json.loads(match.group(0)) if match else None
    except json.JSONDecodeError:
        draft = None
    if draft is None:
        raise WorkspaceError("the draft was not valid JSON. Try again.")
    given = draft.get("cases")
    found = [c for c in given if isinstance(c, dict)] if isinstance(given, list) else []
    if not found:
        raise WorkspaceError("the draft had no tests in it. Try again.")
    cases: list[dict] = []
    for n, c in enumerate(found, 1):
        base = cid = str(c.get("id") or f"test-{n}")
        i = 2
        while cid in {x["id"] for x in cases}:
            cid, i = f"{base}-{i}", i + 1
        cases.append({"id": cid, "tags": c.get("tags") or [], "why": c.get("why") or "",
                      "critical": bool(c.get("critical")),
                      "input": c["input"] if isinstance(c.get("input"), dict) else {},
                      "expect": c["expect"] if isinstance(c.get("expect"), dict) else {}}
                     | ({"calls": _expected(c["calls"])} if "calls" in c else {}))
    return {"summary": "", "system": "", "user": "", "inputs": [], "json_output": False,
            "critical": []} | draft | {"cases": cases}


def _expected(raw: Any) -> dict | None:
    """What a test asks of the tool calls: one that must be made, ones that must not, or none."""
    if not isinstance(raw, dict):
        return None
    must, never = raw.get("must"), raw.get("never")
    if not isinstance(must, dict) or not must.get("name"):
        must = None
    else:
        given = must.get("arguments")
        must = {"name": str(must["name"]), "arguments": given if isinstance(given, dict) else {}}
    return {"must": must, "none": bool(raw.get("none")) and must is None,
            "never": [n for n in never if isinstance(n, str)] if isinstance(never, list) else []}


def blank_tests(root: Path, call_id: str) -> dict:
    """One empty test for the user to fill in, with the app's own prompt. Nothing is sent. A
    prompt that could not be read stays empty: it is the user's to write, not ours to guess."""
    empty = {"id": "test-1", "tags": [], "why": "", "critical": False, "input": {}, "expect": {}}
    return _with_request({"summary": "", "system": "", "user": "", "inputs": [],
                          "json_output": False, "critical": [], "origin": "own",
                          "cases": [empty]}, _call(root, call_id))


def _with_request(draft: dict, call: dict) -> dict:
    """The draft with the app's own prompt in place of whatever the drafter wrote. When the
    prompt could not be read, the drafter's version stays and is marked as reconstructed."""
    real = call["request"]
    out = draft | {"request": {k: real[k] for k in (
        "copied", "fill_system", "prefill", "settings", "tools", "max_tokens", "parsing", "files",
        "not_copied")}}
    if real["json_output"]:
        out["json_output"] = True
    if real.get("tools"):  # a drafted answer with no word on tools means: answer without one
        draft = draft | {"cases": [c | {"calls": c.get("calls") or {
            "must": None, "never": [], "none": bool(c.get("expect"))}} for c in draft["cases"]]}
        out["cases"] = draft["cases"]
    if not real["copied"]:
        return out
    names = real["inputs"]
    cases = [c | {"input": {n: str(c.get("input", {}).get(n, "")) for n in names}}
             for c in draft["cases"]]
    return out | {"system": real["system"] or "", "user": real["user"], "inputs": names,
                  "cases": cases}


def _checks(expect: dict, json_output: bool, calls: dict | None = None) -> list[dict]:
    if calls:
        checks = [{"type": "tool_call", **calls["must"]}] if calls["must"] else []
        checks += [{"type": "no_tool_call", "name": n} for n in calls["never"]]
        if calls["none"]:
            checks = [{"type": "no_tool_call"}, *(_checks(expect, json_output) if expect else [])]
        return checks
    if "contains" in expect:
        return [{"type": "contains", "value": str(expect["contains"])}]
    checks: list[dict] = [{"type": "json_object"}] if json_output else []
    checks += [{"type": "field_equals", "field": k, "value": v} for k, v in expect.items()]
    return checks or [{"type": "json_object"}]


def _bad_calls(calls: dict, tools: list[dict]) -> str | None:
    """Why no model could give the calls a test asks for, if none could."""
    inputs, must = tool_inputs(tools), calls["must"]
    for name in [*([must["name"]] if must else []), *calls["never"]]:
        if name not in inputs:
            return f"names {name}, which is not one of your tools"
    if must is None:
        return None if calls["never"] or calls["none"] else "has no right answer"
    if must["name"] in calls["never"]:
        return f"says {must['name']} both must and must not be called"
    schema = inputs[must["name"]]
    known = schema.get("properties") or {}
    for k, v in must["arguments"].items():
        if k not in known and schema.get("additionalProperties") in (None, False):
            return f"checks {k}, but {must['name']} has no {k}"
        part = {**{x: schema[x] for x in ("$defs", "definitions") if x in schema},
                "properties": {k: known.get(k, {})}}
        if error := next(Draft202012Validator(part).iter_errors({k: v}), None):
            return f"has a wrong value for {k}: {error.message}"
    return None


def _unfinished(draft: dict) -> str | None:
    """Why these tests cannot be approved yet, if they cannot."""
    tools = (draft.get("request") or {}).get("tools")
    if not draft["user"].strip():
        return "write the message your app sends first"
    for c in draft["cases"]:
        if c["input"] and not any(str(v).strip() for v in c["input"].values()):
            return f"{c['id']} has no input"
        calls = _expected(c.get("calls")) if tools else None
        if calls:
            if why := _bad_calls(calls, tools):
                return f"{c['id']} {why}"
            if not calls["none"] or not c["expect"]:
                continue
        named = c["expect"] and all(k.strip() for k in c["expect"])
        if not named or not str(c["expect"].get("contains", "x")).strip():
            return f"{c['id']} has no right answer"
    return None


def _sends(draft: dict) -> dict:
    """The request every test becomes, as it is saved."""
    real = draft.get("request") or {}
    return ({"system": draft["system"]} if draft.get("system") else {}) | {"user": draft["user"]} \
        | {k: real[k] for k in ("fill_system", "prefill", "settings", "tools", "max_tokens",
                                "copied", "not_copied") if real.get(k) is not None}


def _case(c: dict, draft: dict) -> dict:
    """One test, as it is saved."""
    tools = (draft.get("request") or {}).get("tools")
    return {"id": c["id"], "group": c["id"], "split": "dev",
            "origin": "written" if draft.get("origin") == "own" else "generated",
            **({"drafted_by": c["drafted_by"]} if c.get("drafted_by") else {}),
            **({"why": c["why"]} if c.get("why") else {}),
            "critical": bool(c.get("critical")), "tags": c.get("tags", []),
            "input": {k: str(v) for k, v in c["input"].items()},
            "expect": _checks(c["expect"], bool(draft.get("json_output")),
                              _expected(c.get("calls")) if tools else None),
            "confirmed": True}


def saved_tests(root: Path, call_id: str) -> dict:
    """The saved tests of a call, as the page edits them, with the app's prompt as it is now.
    `draft` is None when there are none, or when `problem` says why the page can't show them."""
    obs = obs_dir(root)
    nothing = {"draft": None, "problem": None, "prompt_changed": False, "current": None,
               "calls_per_day": None}
    if not (obs / "workloads.yaml").exists():
        return nothing
    p = load_project(obs)
    w = next((w for w in p.workloads if w.id == call_id), None)
    if w is None or call_id not in p.cases or not p.cases[call_id].cases:
        return nothing
    request = w.request.model_dump(mode="json")
    cases = p.cases[call_id].cases
    draft = {"summary": w.description, "system": w.request.system or "", "user": w.request.user,
             "inputs": list(dict.fromkeys(k for c in cases for k in c.input)),
             "json_output": w.required.json_output, "critical": w.critical_errors,
             "request": request, "cases": [_as_drafted(c) for c in cases]}
    if all(c.origin == "written" for c in cases):
        draft["origin"] = "own"
    for c, shown in zip(cases, draft["cases"], strict=True):
        # Saving writes only what the page knows, so anything else in a test would be lost.
        if Case.model_validate(_case(shown, draft)) != c.model_copy(update={"confirmed": True}):
            return nothing | {"problem": f"{c.id} has something this page can't show. Edit it in "
                                         f".observatory/cases/{call_id}.yaml"}
    now = _with_request(draft, _call(root, call_id))
    now["request"]["parsing"] = {**now["request"]["parsing"], "code_fence": w.parsing.code_fence}
    notes = {"copied", "not_copied"}  # about the prompt, not part of it
    changed = (RequestTemplate.model_validate(_sends(now)).model_dump(exclude=notes)
               != w.request.model_dump(exclude=notes))
    model = p.incumbent
    lab = next((k for k, v in LABS.items() if v[2] == model.base_url), None)
    return {"draft": now, "problem": None, "prompt_changed": changed,
            "current": {"name": model.display_name, "model": model.model,
                        "direct": {"provider": lab, "model": model.model} if lab else None},
            "calls_per_day": w.traffic.calls_per_day if w.traffic else None}


def _as_drafted(c: Case) -> dict:
    """A saved test in the shape the page edits: one right answer, and what it asks of tools."""
    expect: dict[str, Any] = {}
    calls: dict[str, Any] = {"must": None, "never": [], "none": False}
    for check in c.expect:
        if check.type == "field_equals":
            expect[check.field] = check.value
        elif check.type == "contains":
            expect["contains"] = check.value
        elif check.type == "tool_call":
            calls["must"] = {"name": check.name, "arguments": check.arguments}
        elif check.type == "no_tool_call" and check.name:
            calls["never"].append(check.name)
        elif check.type == "no_tool_call":
            calls["none"] = True
    return {"id": c.id, "tags": c.tags, "why": c.why or "", "critical": c.critical,
            "input": dict(c.input), "expect": expect,
            **({"drafted_by": c.drafted_by} if c.drafted_by else {}),
            **({"calls": calls} if calls["must"] or calls["never"] or calls["none"] else {})}


def save_tests(root: Path, workload_id: str, draft: dict, current: dict,
               calls_per_day: int | None) -> dict:
    """Write the approved tests and the current model under .observatory/. The user approved
    each case in the app, so they are saved as confirmed."""
    if problem := _unfinished(draft):
        raise WorkspaceError(problem)
    obs = obs_dir(root)
    (obs / "cases").mkdir(parents=True, exist_ok=True)
    tools = (draft.get("request") or {}).get("tools")
    workload = {"id": workload_id, "description": draft.get("summary") or workload_id,
                "task_type": "agentic" if tools else "extraction",
                "sources": draft.get("sources", []),
                "request": _sends(draft),
                "parsing": (draft.get("request") or {}).get("parsing") or {},
                "required": {"json_output": bool(draft.get("json_output")),
                             "tools": bool(tools)},
                "critical_errors": draft.get("critical", [])}
    saved = []
    if (obs / "workloads.yaml").exists():
        saved = (yaml.safe_load((obs / "workloads.yaml").read_text()) or {}).get("workloads", [])
    others = [w for w in saved if w.get("id") != workload_id]
    before = next((w for w in saved if w.get("id") == workload_id), {})
    # Not on this page, so saving it must not erase them: limits set by hand, and the priority.
    workload |= {k: before[k] for k in ("constraints", "acceptance", "priority")
                 if before.get(k)}
    if (context := (before.get("required") or {}).get("min_context")) is not None:
        workload["required"]["min_context"] = context
    if calls_per_day:
        workload["traffic"] = {"calls_per_day": calls_per_day}
    cases = [_case(c, draft) for c in draft["cases"]]
    deployments = _deployments(obs)
    route = (OPENROUTER_BASE, OPENROUTER_KEY_ENV, "openai_compat", current["model"])
    direct = current.get("direct")
    if direct and direct.get("provider") in LABS:  # the lab's own API, as the app calls it
        _, kind, base, env = LABS[direct["provider"]]
        route = (base, env, kind, direct["model"])
    incumbent = {"id": "current", "name": current["name"], "role": "incumbent",
                 "provider": route[2], "model": route[3],
                 "base_url": route[0], "api_key_env": route[1],
                 "price": {"input_per_mtok": current["input_per_mtok"],
                           "output_per_mtok": current["output_per_mtok"],
                           "source": "openrouter.ai/api/v1/models",
                           "as_of": date.today().isoformat()}}
    if demo.on():
        incumbent = demo.incumbent(current)
    deployments = [incumbent] + [d for d in deployments if d["role"] != "incumbent"]
    (obs / "workloads.yaml").write_text(yaml.safe_dump(
        {"version": 1, "workloads": others + [workload]}, sort_keys=False, width=100))
    (obs / "deployments.yaml").write_text(yaml.safe_dump(
        {"version": 1, "deployments": deployments}, sort_keys=False, width=100))
    (obs / "cases" / f"{workload_id}.yaml").write_text(yaml.safe_dump(
        {"version": 1, "workload": workload_id, "cases": cases}, sort_keys=False, width=100))
    load_project(obs)  # refuse to leave invalid files: raises with the reason
    if demo.on():
        demo.write_scripts(obs)
    return project_state(root) or {}


def _deployments(obs: Path) -> list[dict]:
    path = obs / "deployments.yaml"
    if not path.exists():
        return []
    return (yaml.safe_load(path.read_text()) or {}).get("deployments", [])


def frontier_models() -> list[dict]:
    """Every text model OpenRouter lists, with prices, sorted by provider then name. Apps run on
    old models too, so one that OpenRouter is about to drop stays, with the day it `ends`, after
    its provider's others. A lab can end a model on its own API sooner, which this can't show."""
    if demo.on():
        return demo.frontier()
    r = httpx.get(f"{OPENROUTER_BASE}/models", timeout=30)
    r.raise_for_status()
    out = []
    for m in r.json()["data"]:
        if "text" not in ((m.get("architecture") or {}).get("output_modalities") or ["text"]):
            continue  # image and audio generators cannot be the current model of a text job
        p = m.get("pricing") or {}
        try:
            i, o = float(p.get("prompt") or 0) * 1e6, float(p.get("completion") or 0) * 1e6
        except ValueError:
            continue
        if i < 0 or o < 0:
            continue  # a router, which has no price of its own: it picks a model for each call
        full = m.get("name", m["id"])
        provider, _, name = full.partition(": ")
        if not name:  # no "Provider: " prefix; fall back to the id's organisation
            provider, name = m["id"].split("/")[0], full
        out.append({"model": m["id"], "name": name, "provider": provider, "input_per_mtok": i,
                    "output_per_mtok": o, "context": m.get("context_length"),
                    "can_draft": _can_draft(m), "ends": m.get("expiration_date") or None})
    ending = {m["model"] for m in out if m["ends"]}  # a batch or free copy goes with its model
    return sorted(out, key=lambda m: (m["provider"].lower(), m["model"].split(":")[0] in ending,
                                      m["name"].lower()))


# 4. models ------------------------------------------------------------------------------------

def _any_price(prof: Profile) -> Profile:
    """The same call, for a model the user asks for: it may cost more than the current one."""
    return replace(prof, incumbent_cost_per_call=None)


def _pick(pick: Pick, prof: Profile) -> dict:
    """A model to try, as the page shows it, with the settings it would run on."""
    e = pick.candidate.endpoint
    d = deployment_for(pick, prof, schema=None).model_dump(mode="json", exclude_none=True)
    return {"model": pick.model.id, "name": pick.model.name,
            "host": e.provider, "precision": e.precision, "context": e.context,
            "input_per_mtok": e.input_per_mtok, "output_per_mtok": e.output_per_mtok,
            "monthly_cost": pick.monthly_cost, "monthly_savings": pick.monthly_savings,
            "way": pick.way, "why": pick.why, "fact": pick.fact, "score": pick.score,
            "size_b": size(pick.model).total_b, "size": label(size(pick.model)),
            "hosts": pick.other_hosts + 1, "risks": pick.risks,
            "deployment": demo.offline(d) if demo.on() else d}


def candidates(root: Path, workload_id: str, refresh: bool = False,
               priority: Priority | None = None, also: list[str] | None = None) -> dict:
    """Open-weight models from the catalog to try out, each with why it is there and its risks.
    `priority` tries another answer to "what matters most" than the one saved with the call.
    `also` are models the user asked for: they come on top of the picks."""
    obs = obs_dir(root)
    p = load_project(obs)
    w = p.workload(workload_id)
    priority = priority or w.priority
    prof = selection_profile(p, workload_id, _cap(p, workload_id))
    warnings: list[str] = []
    speeds = None  # why the hosts' speeds are unknown, when they are
    if demo.on():
        prof, elig = demo.field(prof, p.incumbent)
        _, asked = demo.field(prof, p.incumbent, every_size=True)
        names = {c.model.id: c.model.name for c in asked.eligible}
    else:
        now = datetime.now(UTC)
        cat, warnings = _catalog(obs, now, refresh)
        resolved = resolve(cat, load_patches(obs / "catalog"))
        elig = eligible(resolved, prof, w.constraints, load_licenses(), now=now)
        asked = eligible(resolved, _any_price(prof), w.constraints, load_licenses(), now=now)
        names = {m.id: m.name for m in resolved.catalog.models}
        warnings = warnings + staleness(cat, now)
        if all(e.latency_ms is None for e in cat.endpoints):
            speeds = ("Press Refresh to load how fast each host is."
                      if os.environ.get(OPENROUTER_KEY_ENV) else
                      f"Set {OPENROUTER_KEY_ENV} and press Refresh to compare speeds.")
    sel = choose(elig, prof, priority)
    picks = [_pick(pick, prof) for pick in sel.picks]
    fell_short = {s.model_id: s.why for s in sel.skipped}
    why_not = _why_not(asked)
    left_out = []  # models the user asked for that cannot take the tests now
    for mid in dict.fromkeys(also or []):
        if any(x["model"] == mid for x in picks):
            continue
        extra = add(mid, asked, prof, priority, fell_short.get(mid))
        if extra is not None:
            picks.append(_pick(extra, prof))
        else:
            left_out.append({"model": mid, "name": names.get(mid, mid),
                             "why": why_not.get(mid, "no longer listed")})
    able = {c.model.id: c.model for c in asked.eligible}
    shown = {x["model"] for x in picks}
    for x in picks:  # the other sizes it comes in that can take the tests, for the user to turn on
        sizes = siblings(able[x["model"]], able.values(), lambda i: i in shown)
        x["sizes"] = [_pick(extra, prof) for m in sizes if m.id != x["model"] and
                      (extra := add(m.id, asked, prof, priority, fell_short.get(m.id)))]
    seen = considered(elig.excluded, [c.model.id for c in elig.eligible],
                      [pk.model.id for pk in sel.picks], names,
                      {s.model_id: s.why for s in sel.skipped})
    return {"current": {"model": prof.incumbent_model, "cost_per_call":
                        prof.incumbent_cost_per_call, "monthly_cost": prof.monthly_cost},
            "calls_per_day": w.traffic.calls_per_day if w.traffic else None,
            "eligible": len(elig.eligible), "excluded": elig.by_rule(), "picks": picks,
            "left_out": left_out,
            "priority": priority, "speeds": speeds,
            "history": prof.history, "shortfall": sel.shortfall, "warnings": warnings,
            "tryout": tryout_tests(p, workload_id),
            "considered": seen | demo.looked_at(w) if demo.on() else seen}


def every_model(root: Path, workload_id: str, priority: Priority | None = None) -> list[dict]:
    """Every open model, for the user to add one by name: what it would cost for this call, the
    other sizes it comes in, or why it cannot take the tests."""
    obs = obs_dir(root)
    p = load_project(obs)
    w = p.workload(workload_id)
    priority = priority or w.priority
    prof = selection_profile(p, workload_id, _cap(p, workload_id))
    if demo.on():
        prof, elig = demo.field(prof, p.incumbent, every_size=True)
        out = demo.unfit(w)
    else:
        now = datetime.now(UTC)
        cat, _ = _catalog(obs, now, False)
        resolved = resolve(cat, load_patches(obs / "catalog"))
        elig = eligible(resolved, _any_price(prof), w.constraints, load_licenses(), now=now)
        names = {m.id: m.name for m in resolved.catalog.models}
        out = [{"model": mid, "name": names.get(mid, mid), "why": why}
               for mid, why in _why_not(elig).items()]
    hosts: dict[str, list] = {}
    for c in elig.eligible:
        hosts.setdefault(c.model.id, []).append(c)
    families: dict[str | None, list] = {}
    for cs in hosts.values():
        families.setdefault(family(cs[0].model), []).append(cs[0].model)
    fits = []
    for mid, cs in hosts.items():
        m, c = cs[0].model, best_host(cs, prof, priority)
        fits.append({
            "model": mid, "name": m.name, "why": None,
            "input_per_mtok": c.endpoint.input_per_mtok,
            "output_per_mtok": c.endpoint.output_per_mtok,
            "monthly_cost": c.call_cost * prof.calls_per_day * 30 if prof.calls_per_day else None,
            "sizes": [x.id for x in siblings(m, families[family(m)])]})
    return sorted(fits + [x | {"input_per_mtok": None, "output_per_mtok": None,
                               "monthly_cost": None, "sizes": [x["model"]]} for x in out],
                  key=lambda x: (x["name"].lower(), x["model"]))


def _catalog(obs: Path, now: datetime, refresh: bool) -> tuple[Catalog, list[str]]:
    """The saved list of models, or a new one when there is none or one is asked for."""
    snap = obs / "catalog" / "snapshot.json"
    if not refresh and (cat := load_snapshot(snap)) is not None:
        return cat, []
    with catalog_client() as client:
        result = sync(client, at=now, key=os.environ.get(OPENROUTER_KEY_ENV))
    write_snapshot(result.catalog, snap)
    return result.catalog, result.warnings


def tryout_tests(p: Any, workload_id: str) -> list[dict]:
    """The tests a tryout would use, or none when there are too few tests to need one."""
    cases = [c for c in p.cases[workload_id].cases if c.confirmed and c.split == "dev"]
    critical = {c.id: c.critical for c in cases}
    return [{"id": i, "critical": critical[i]} for i in telling(cases)] \
        if len(cases) > TESTS else []


RULE_LABELS = {
    "variant": "a preview or free route", "service_tier": "a limited service tier",
    "provider": "a host you excluded", "status": "not available right now",
    "uptime": "unreliable uptime", "license": "license does not allow it",
    "gated": "download needs approval", "expiring": "being retired soon",
    "region": "not in your region", "precision": "too heavily compressed",
    "structured_outputs": "cannot guarantee JSON", "tools": "cannot use tools",
    "context": "too small for your inputs", "max_output": "answers too short",
    "reasoning": "cannot turn its thinking off", "price": "no published price",
    "price_ceiling": "over your price limit", "cost_vs_current": "not cheaper than now",
}


def _main_rule(excluded: list, fit: set[str]) -> dict[str, str]:
    """Why no host of a model would do: the rule most of them failed."""
    rules: dict[str, list[str]] = {}
    for x in excluded:
        if x.model_id not in fit:
            rules.setdefault(x.model_id, []).append(x.rule)
    return {mid: max(dict.fromkeys(rs), key=rs.count) for mid, rs in rules.items()}


def _why_not(elig: Eligibility) -> dict[str, str]:
    fit = {c.model.id for c in elig.eligible}
    return {mid: RULE_LABELS.get(rule, rule.replace("_", " "))
            for mid, rule in _main_rule(elig.excluded, fit).items()}


def considered(excluded: list, fit: list[str], picked: list[str], names: dict[str, str],
               tested: dict[str, str]) -> dict:
    """How the picks were reached: every model looked at, the ones that fit, the ones your own
    tests already ruled out, and why no host of the rest would do (the rule most of them failed)."""
    fit_set = set(fit)
    rule_by_model = _main_rule(excluded, fit_set)
    groups: dict[str, list[str]] = {}
    for model_id, rule in rule_by_model.items():
        groups.setdefault(rule, []).append(names.get(model_id, model_id))
    out = sorted(({"rule": r, "label": RULE_LABELS.get(r, r.replace("_", " ")),
                   "count": len(ms), "examples": sorted(ms)[:3]} for r, ms in groups.items()),
                 key=lambda g: -g["count"])
    runners = [names.get(m, m) for m in dict.fromkeys(fit) if m not in {*picked, *tested}]
    return {"models": len(fit_set) + len(rule_by_model), "fit": len(fit_set),
            "picked": len(picked), "out": out, "runners_up": runners[:8],
            "tested": [{"name": names.get(m, m), "why": why} for m, why in tested.items()]}


def set_traffic(root: Path, workload_id: str, calls_per_day: int) -> dict:
    """Save how many calls a day the app makes: every price a month is worked out from it."""
    if calls_per_day < 1:
        raise WorkspaceError("calls a day must be 1 or more")
    obs = obs_dir(root)
    load_project(obs).workload(workload_id)  # refuse a call that isn't there
    path = obs / "workloads.yaml"
    data = yaml.safe_load(path.read_text())
    for w in data["workloads"]:
        if w["id"] == workload_id:
            w["traffic"] = {**(w.get("traffic") or {}), "calls_per_day": calls_per_day}
    path.write_text(yaml.safe_dump(data, sort_keys=False, width=100))
    return {"calls_per_day": calls_per_day}


def use_models(root: Path, chosen: list[dict], workload_id: str | None = None,
               priority: Priority | None = None) -> dict:
    """Replace the candidate deployments with the chosen ones, and keep what they were chosen for
    with the call: it also settles ties once the answers are in."""
    obs = obs_dir(root)
    if workload_id and priority:
        path = obs / "workloads.yaml"
        data = yaml.safe_load(path.read_text())
        for w in data["workloads"]:
            if w["id"] == workload_id:
                w["priority"] = priority
        path.write_text(yaml.safe_dump(data, sort_keys=False, width=100))
    keep = [d for d in _deployments(obs) if d["role"] == "incumbent"]
    (obs / "deployments.yaml").write_text(yaml.safe_dump(
        {"version": 1, "deployments": keep + [d | {"role": "candidate"} for d in chosen]},
        sort_keys=False, width=100))
    load_project(obs)
    if demo.on():
        demo.write_scripts(obs)
    return project_state(root) or {}


# 5. run and assess ----------------------------------------------------------------------------

_RUNNING: dict[str, dict[str, Any]] = {}
_ONE_FINAL = threading.Lock()  # so a double click cannot start the same final twice


def _cap(p: Any, workload_id: str) -> int:
    """The app's own limit on the answer, so every model gets the room it would get there."""
    return p.workload(workload_id).request.max_tokens or OUTPUT_CAP


def estimate(root: Path, workload_id: str, budget_usd: float | None) -> dict:
    p = load_project(obs_dir(root))
    plan = build_plan(p, workload_id, split="dev", budget_usd=budget_usd,
                      max_output_tokens=_cap(p, workload_id))
    return {"plan": json.loads(plan.model_dump_json()), "requests": plan.requests,
            "typical_usd": plan.typical_usd, "ceiling_usd": plan.ceiling_usd,
            "names": {d.id: d.display_name for d in p.deployments},
            "destinations": sorted({d.destination for d in plan.deployments}),
            # behind a router, the companies that really read the tests
            "hosts": sorted({d.host for d in p.deployments if d.host and d.provider != "offline"})}


def start_run(root: Path, workload_id: str, budget_usd: float) -> str:
    if demo.on():
        demo.write_scripts(obs_dir(root), workload_id)  # answers for the tests as they are now
    p = load_project(obs_dir(root))
    plan = build_plan(p, workload_id, split="dev", budget_usd=budget_usd,
                      max_output_tokens=_cap(p, workload_id))
    if plan.ceiling_usd > budget_usd:
        raise WorkspaceError(f"This could cost up to ${plan.ceiling_usd:.2f}, over your "
                             f"${budget_usd:.2f} limit. Raise the limit or test fewer models.")
    rid = new_run_id()
    _in_background(rid, plan.requests, lambda factory: run_plan(
        p, plan, run_id=rid, provider_factory=factory, wait=True))
    return rid


def open_run(root: Path, workload_id: str) -> dict:
    """The latest run of a call, if it is still going or waiting for its finalists."""
    db = obs_dir(root) / "runs" / "observatory.db"
    if db.exists():
        store = Store(db)
        try:
            runs = [r for r in store.list_runs() if r.workload_id == workload_id]
        finally:
            store.close()
        run = max(runs, key=lambda r: (r.created_at, r.id), default=None)
        if run and (run.status == "waiting" or not _RUNNING.get(run.id, {"done": True})["done"]):
            return {"run_id": run.id, "waiting": run.status == "waiting"}
    return {"run_id": None, "waiting": False}


def start_final(root: Path, run_id: str, models: list[str],
                limit_usd: float | None = None) -> None:
    """Send the other tests to the models the user approved, and to the current one. With none,
    the run ends at its tryout. `limit_usd` is a new limit the user agreed to for the whole run."""
    p = load_project(obs_dir(root))
    with _ONE_FINAL:
        run, spent = _run_and_spent(p, run_id)
        if run.status != "waiting" or not _RUNNING.get(run_id, {"done": True})["done"]:
            raise WorkspaceError("This run isn't waiting for a final.")
        rules = tryout_of(p, run_id)
        ranked = [*rules.finalists, *rules.out]  # best first
        if strangers := set(models) - set(ranked):
            raise WorkspaceError(f"Not in this run's tryout: {', '.join(sorted(strangers))}.")
        plan = load_plan(p.root / "plans" / f"{run.plan_id}.yaml")
        takers = [d for d in plan.deployments if d.id in models or (models and d.current)]
        most = spent + sum(d.rest_ceiling_usd for d in takers)
        limit = run.budget_usd if limit_usd is None else limit_usd
        if limit is not None and most > limit:
            raise WorkspaceError(f"This final could bring the run to ${most:.2f}, over your "
                                 f"${limit:.2f} limit. Raise the limit or leave a model out.")
        as_it_was = as_run(p, run)
        go_on(as_it_was, run_id, [d for d in ranked if d in models], limit)
        if models:
            _in_background(run_id, sum(d.rest_requests for d in takers),
                           lambda factory: resume_run(as_it_was, run_id, provider_factory=factory))


def _run_and_spent(p: Any, run_id: str) -> tuple[Run, float]:
    store = Store(p.root / "runs" / "observatory.db")
    try:
        return store.get_run(run_id), store.spent(run_id)
    finally:
        store.close()


def _in_background(rid: str, planned: int, send: Callable[[Any], Any]) -> None:
    _RUNNING[rid] = {"planned": planned, "error": None, "done": False}

    def work() -> None:
        try:
            send(demo.paced if demo.on() else None)
        except Exception as e:  # noqa: BLE001 - reported to the app
            _RUNNING[rid]["error"] = str(e)
        _RUNNING[rid]["done"] = True

    threading.Thread(target=work, daemon=True).start()


def full_test(root: Path, run_id: str, model: str) -> None:
    """Give a model that went out in the tryout the other tests, in the same run and on the tests
    and models as that run used them."""
    p = load_project(obs_dir(root))
    run, _ = _run_and_spent(p, run_id)
    if not _RUNNING.get(run_id, {"done": True})["done"]:
        raise WorkspaceError("This run is still going. Try again when it's done.")
    if run.finalists is None or model not in why_out(p, run_id):
        raise WorkspaceError("That model didn't go out in this run's tryout.")
    plan = load_plan(p.root / "plans" / f"{run.plan_id}.yaml")
    calls, usd = rest_of(plan, model, with_current=not run.finalists)
    as_it_was = as_run(p, run)
    go_on(as_it_was, run_id, [*run.finalists, model],
          None if run.budget_usd is None else run.budget_usd + usd)
    _in_background(run_id, calls, lambda factory: resume_run(
        as_it_was, run_id, provider_factory=factory))


def run_status(root: Path, run_id: str) -> dict:
    # copied before the run is read: if it ends in between, this answer is only a little old
    state = dict(_RUNNING.get(run_id, {"planned": None, "error": None, "done": True}))
    store = Store(obs_dir(root) / "runs" / "observatory.db")
    try:
        trials = store.trials(run_id)
        run = next((r for r in store.list_runs() if r.id == run_id), None)  # None: not begun yet
    finally:
        store.close()
    p = load_project(obs_dir(root))
    waiting = bool(run) and run.status == "waiting" and state["done"]
    out = why_out(p, run_id) if run and (run.finalists is not None or waiting) else {}
    lineup = _lineup(p, run) if waiting else None
    last: dict[tuple[str, str], Any] = {}
    for t in trials:  # retries: the latest attempt for each model and test stands
        if t.status != "sent":
            last.pop((t.deployment_id, t.case_id), None)
            last[(t.deployment_id, t.case_id)] = t
    done = list(last.values())
    graded: dict[str, dict[str, str]] = {}
    if done:
        p, graded = _graded(p, run_id)
    names = {d.id: d.display_name for d in p.deployments}
    at = {d.id: d.base_url for d in p.deployments}
    failed: dict[str, dict] = {}
    for t in done:
        if t.status == "error":
            reached = (t.error or "").startswith("HTTP ")  # else it is our side that says so
            failed[t.deployment_id] = {
                "count": failed.get(t.deployment_id, {}).get("count", 0) + 1,
                "by": _provider(at.get(t.deployment_id)) if reached else None,
                "said": _said(t.error or "no reason was recorded")}
    cells: dict[str, dict[str, str]] = {}
    stats: dict[str, dict] = {}
    for t in done:
        kind = graded[t.deployment_id][t.case_id]
        cells.setdefault(t.deployment_id, {})[t.case_id] = kind
        s = stats.setdefault(t.deployment_id, {"answered": 0, "passed": 0, "errors": 0,
                                               "cutoff": 0, "cost": 0.0, "times": []})
        s["answered"] += 1
        s["passed"] += kind == "pass"
        s["errors"] += kind == "error"
        s["cutoff"] += kind == "cutoff"
        s["cost"] += t.cost_usd or 0.0
        if t.total_ms is not None:
            s["times"].append(t.total_ms)
    for s in stats.values():
        times = sorted(s.pop("times"))
        s["median_ms"] = times[len(times) // 2] if times else None
    latest = [{"model": t.deployment_id, "name": names.get(t.deployment_id, t.deployment_id),
               "test": t.case_id, "kind": cells[t.deployment_id][t.case_id], "ms": t.total_ms,
               "excerpt": (t.output_text or _asked_for(t) or t.error or "")[:220]}
              for t in done[-6:]][::-1]
    return {"run_id": run_id, "planned": _planned(run) if run else state["planned"],
            "tryout": run.tryout if run else [], "finalists": run.finalists if run else None,
            "out": {d: o.why for d, o in out.items()}, "waiting": waiting, "lineup": lineup,
            "finished": len(done),
            # from what was saved, so it is right after a pause or a restart too
            "seconds": sum(t.total_ms or 0 for t in trials) / 1000
            * (demo.PACE if demo.on() else 1),
            "cells": cells, "stats": stats, "latest": latest, "names": names,
            "failed": failed,
            "models": run.deployment_ids if run else [], "tests": run.case_ids if run else [],
            "done": state["done"] and not waiting, "error": state["error"]}


def _provider(base_url: str | None) -> str | None:
    """Who answers at an address, by the name people know."""
    if base_url is None:
        return None
    known = {OPENROUTER_BASE: "OpenRouter"} | {base: name for name, _, base, _ in LABS.values()}
    return known.get(base_url) or httpx.URL(base_url).host


def _said(error: str) -> str:
    """The provider's own words in a recorded error, or the whole of it when there are none."""
    status, _, body = error.partition(": ")
    if not status.startswith("HTTP "):
        return error
    try:
        told = json.loads(body)
    except ValueError:  # only the start of a long one is kept
        cut = re.search(r'"message"\s*:\s*("(?:[^"\\]|\\.)*")', body)
        return json.loads(cut[1], strict=False) if cut else error
    why = told.get("error") if isinstance(told, dict) else None
    if isinstance(why, dict):
        raw = (why.get("metadata") or {}).get("raw")  # OpenRouter passes on what the host said
        if isinstance(raw, str) and raw.strip():
            inner = _said(f"{status}: {raw}")
            return raw if inner == f"{status}: {raw}" else inner
        why = why.get("message")
    return why if isinstance(why, str) and why.strip() else error


def _lineup(p: Any, run: Run) -> dict:
    """What the user needs to choose the finalists: who got through, what each model answered, and
    what sending each the other tests would take."""
    from observatory.report.terminal import load_view
    from observatory.web.assess import grade_grid
    view = load_view(p, run.id)
    grid = grade_grid(view)
    plan = load_plan(p.root / "plans" / f"{run.plan_id}.yaml")
    return {"through": tryout_of(p, run.id).finalists,
            "critical": [c for c in run.tryout if view.cases[c].critical],
            "answers": {d: {c: row[c] for c in run.tryout if c in row} for d, row in grid.items()},
            "each": {d.id: {"calls": d.rest_requests, "typical_usd": d.rest_typical_usd,
                            "max_usd": d.rest_ceiling_usd} for d in plan.deployments},
            "spent_usd": _run_and_spent(p, run.id)[1], "limit_usd": run.budget_usd}


def _planned(run: Run) -> int:
    """Calls a run will make: at most, until its tryout is decided."""
    models, rest = len(run.deployment_ids), len(run.case_ids) - len(run.tryout)
    if run.tryout:
        on = FINALISTS if run.finalists is None else len(run.finalists)
        return (models * len(run.tryout) + (rest * (on + 1) if on else 0)) * run.repeats
    return models * rest * run.repeats


def _asked_for(t: Any) -> str:
    """The tools a reply asks for, as it would be written in code."""
    return ", ".join(f"{c.name}({c.arguments})" for c in t.tool_calls or [])


def _graded(p: Any, run_id: str) -> tuple[Any, dict[str, dict[str, str]]]:
    """Grade what has arrived so far, with the same fixed rules as the final assessment. Also
    returns the project as this run saw it."""
    from observatory.report.terminal import load_view
    from observatory.web.assess import grade_grid
    view = load_view(p, run_id)
    return view.project, {d: {c: v["kind"] for c, v in row.items()}
                          for d, row in grade_grid(view).items()}
