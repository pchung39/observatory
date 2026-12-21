"""What the local app does for each step, on a project folder. The API layer only calls these.

1. open: a local folder, or a GitHub URL cloned to ~/.observatory/repos
2. scan: deterministic discovery of model calls and the harness around each one
3. tests: drafted by a model through OpenRouter (after the user approves what is sent), then
   edited and approved by the user, saved under <project>/.observatory/
4. models: three open-weight picks from the live catalog, plus the current model
5. run and assess: every approved test on every model, graded by fixed rules
"""

import ast
import json
import re
import subprocess
import threading
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import yaml

from observatory.catalog.merge import load_licenses, load_patches, resolve, staleness
from observatory.catalog.sync import catalog_client, load_snapshot, sync, write_snapshot
from observatory.contracts import load_project
from observatory.discovery import discover
from observatory.discovery.harness import build
from observatory.discovery.scan import scan as raw_scan
from observatory.plan import build_plan
from observatory.runner.run import new_run_id, run_plan
from observatory.runner.store import Store
from observatory.selection.deploy import OPENROUTER_BASE, OPENROUTER_KEY_ENV, deployment_for
from observatory.selection.eligibility import eligible
from observatory.selection.picks import choose
from observatory.selection.profile import profile as selection_profile

REPOS = Path.home() / ".observatory" / "repos"
GITHUB = re.compile(r"^(https://github\.com/|git@github\.com:)[\w.-]+/[\w.-]+?(\.git)?/?$")


class WorkspaceError(Exception):
    pass


# 1. open --------------------------------------------------------------------------------------

def open_source(source: str) -> Path:
    """A local folder as it is, or a GitHub repo cloned (shallow) once and reused."""
    source = source.strip()
    if GITHUB.match(source):
        name = source.rstrip("/").removesuffix(".git").split("/")[-1].split(":")[-1]
        dest = REPOS / name
        if not dest.exists():
            REPOS.mkdir(parents=True, exist_ok=True)
            r = subprocess.run(["git", "clone", "--depth", "1", source, str(dest)],
                               capture_output=True, text=True, timeout=300)
            if r.returncode != 0:
                raise WorkspaceError(f"git clone failed: {r.stderr.strip()[-300:]}")
        return dest
    path = Path(source).expanduser().resolve()
    if not path.is_dir():
        raise WorkspaceError(f"not a folder: {path}")
    return path


# 2. scan --------------------------------------------------------------------------------------

def _harnesses(root: Path) -> dict[tuple[str, int], dict]:
    """The harness of every call, keyed by where the call is: entries can share a name."""
    s = raw_scan(root)
    out = {}
    for e in s.entries:
        out[(e.workload.call.path, e.workload.call.line)] = build(s, e).model_dump(by_alias=True)
    if s.ts is not None:
        from observatory.discovery import harness_ts
        for e in s.ts.entries:
            w = e.workload
            out[(w.call.path, w.call.line)] = harness_ts.build(
                str(s.root), s.ts, e).model_dump(by_alias=True)
    return out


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
        ids.append(f"{w.name}-{provider}" if len(clash) == 1 else f"{w.name}-{w.call.line}")
    return ids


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


def scan(root: Path) -> dict:
    """Every model call the code shows, with its harness. Reads source only; runs nothing."""
    inv = discover(root)
    harness = _harnesses(root)
    calls = []
    for cid, w in zip(_call_ids(inv.workloads), inv.workloads, strict=True):
        calls.append({"id": cid, "workload": w.model_dump(),
                      "harness": harness.get((w.call.path, w.call.line)),
                      "agent": _agent_loop(root, w),
                      "snippet": _snippet(root, w.call.path, w.call.line)})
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
    obs = root / ".observatory"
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

DRAFTER = "anthropic/claude-sonnet-4.5"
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
    {"id": "short-kebab-id", "tags": ["situation"], "why": "what this tests and why it matters",
     "input": {"placeholder": "value"},
     "expect": {"field.path": "expected value"} for JSON answers, or {"contains": "text"},
     "critical": false}
  ]
}
Write 12 to 20 cases: the common path, edge cases, inputs that tempt a plausible wrong answer,
missing or ambiguous information, and the mistakes in "critical". Expected answers must follow
from the input alone. Prefer realistic inputs."""


def draft_preview(root: Path, call_id: str, drafter: str = DRAFTER) -> dict:
    """Exactly what drafting would send, so the user can approve it first."""
    scanned = {c["id"]: c for c in scan(root)["calls"]}
    if call_id not in scanned:
        raise WorkspaceError(f"no call with id {call_id}")
    c = scanned[call_id]
    files = sorted({c["workload"]["path"], c["workload"]["call"]["path"]})
    code = "\n\n".join(f"# file: {f}\n{(root / f).read_text(errors='replace')[:20000]}"
                       for f in files)
    facts = {"call": c["workload"], "harness": c["harness"]}
    user = f"Static analysis:\n{json.dumps(facts, indent=1)[:12000]}\n\nCode:\n{code}"
    return {"model": drafter, "destination": "openrouter.ai", "files": files,
            "characters": len(DRAFT_SYSTEM) + len(user),
            "messages": [{"role": "system", "content": DRAFT_SYSTEM},
                         {"role": "user", "content": user}]}


def _key() -> str:
    import os
    key = os.environ.get(OPENROUTER_KEY_ENV)
    if not key:
        raise WorkspaceError(f"set {OPENROUTER_KEY_ENV} in the shell that starts Observatory")
    return key


def draft_tests(root: Path, call_id: str, drafter: str = DRAFTER) -> dict:
    preview = draft_preview(root, call_id, drafter)
    r = httpx.post(f"{OPENROUTER_BASE}/chat/completions", timeout=180,
                   headers={"authorization": f"Bearer {_key()}"},
                   json={"model": drafter, "messages": preview["messages"],
                         "response_format": {"type": "json_object"}, "max_tokens": 8000})
    if r.status_code != 200:
        raise WorkspaceError(f"drafting failed: HTTP {r.status_code} {r.text[:300]}")
    text = r.json()["choices"][0]["message"]["content"]
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        raise WorkspaceError("the drafter did not return JSON")
    return json.loads(match.group(0))


def _checks(expect: dict, json_output: bool) -> list[dict]:
    if "contains" in expect:
        return [{"type": "contains", "text": str(expect["contains"])}]
    checks: list[dict] = [{"type": "json_object"}] if json_output else []
    checks += [{"type": "field_equals", "field": k, "value": v} for k, v in expect.items()]
    return checks or [{"type": "json_object"}]


def save_tests(root: Path, workload_id: str, draft: dict, current: dict,
               calls_per_day: int | None) -> dict:
    """Write the approved tests and the current model under .observatory/. The user approved
    each case in the app, so they are saved as confirmed."""
    obs = root / ".observatory"
    (obs / "cases").mkdir(parents=True, exist_ok=True)
    workload = {"id": workload_id, "description": draft.get("summary", workload_id),
                "task_type": "extraction", "sources": draft.get("sources", []),
                "request": {"system": draft.get("system") or None, "user": draft["user"]},
                "required": {"json_output": bool(draft.get("json_output"))},
                "critical_errors": draft.get("critical", [])}
    if calls_per_day:
        workload["traffic"] = {"calls_per_day": calls_per_day}
    if workload["request"]["system"] is None:
        del workload["request"]["system"]
    cases = [{"id": c["id"], "group": c["id"], "split": "dev", "origin": "generated",
              "critical": bool(c.get("critical")), "tags": c.get("tags", []),
              "input": {k: str(v) for k, v in c["input"].items()},
              "expect": _checks(c["expect"], bool(draft.get("json_output"))),
              "confirmed": True} for c in draft["cases"]]
    deployments = _deployments(obs)
    incumbent = {"id": "current", "name": current["name"], "role": "incumbent",
                 "provider": "openai_compat", "model": current["model"],
                 "base_url": OPENROUTER_BASE, "api_key_env": OPENROUTER_KEY_ENV,
                 "price": {"input_per_mtok": current["input_per_mtok"],
                           "output_per_mtok": current["output_per_mtok"],
                           "source": "openrouter.ai/api/v1/models",
                           "as_of": date.today().isoformat()}}
    deployments = [incumbent] + [d for d in deployments if d["role"] != "incumbent"]
    others = []
    if (obs / "workloads.yaml").exists():
        old = yaml.safe_load((obs / "workloads.yaml").read_text()) or {}
        others = [w for w in old.get("workloads", []) if w.get("id") != workload_id]
    (obs / "workloads.yaml").write_text(yaml.safe_dump(
        {"version": 1, "workloads": others + [workload]}, sort_keys=False, width=100))
    (obs / "deployments.yaml").write_text(yaml.safe_dump(
        {"version": 1, "deployments": deployments}, sort_keys=False, width=100))
    (obs / "cases" / f"{workload_id}.yaml").write_text(yaml.safe_dump(
        {"version": 1, "workload": workload_id, "cases": cases}, sort_keys=False, width=100))
    load_project(obs)  # refuse to leave invalid files: raises with the reason
    return project_state(root) or {}


def _deployments(obs: Path) -> list[dict]:
    path = obs / "deployments.yaml"
    if not path.exists():
        return []
    return (yaml.safe_load(path.read_text()) or {}).get("deployments", [])


def frontier_models() -> list[dict]:
    """Every model OpenRouter lists, with prices, for choosing the current model."""
    r = httpx.get(f"{OPENROUTER_BASE}/models", timeout=30)
    r.raise_for_status()
    out = []
    for m in r.json()["data"]:
        p = m.get("pricing") or {}
        try:
            i, o = float(p.get("prompt") or 0) * 1e6, float(p.get("completion") or 0) * 1e6
        except ValueError:
            continue
        out.append({"model": m["id"], "name": m.get("name", m["id"]), "input_per_mtok": i,
                    "output_per_mtok": o, "context": m.get("context_length")})
    return out


# 4. models ------------------------------------------------------------------------------------

def candidates(root: Path, workload_id: str, refresh: bool = False) -> dict:
    """Three open-weight picks from the catalog, with why, evidence and risks."""
    obs = root / ".observatory"
    snap = obs / "catalog" / "snapshot.json"
    now = datetime.now(UTC)
    cat = None if refresh else load_snapshot(snap)
    warnings: list[str] = []
    if cat is None:
        with catalog_client() as client:
            result = sync(client, at=now)
        cat, warnings = result.catalog, result.warnings
        write_snapshot(cat, snap)
    p = load_project(obs)
    prof = selection_profile(p, workload_id)
    licenses = load_licenses()
    elig = eligible(resolve(cat, load_patches(obs / "catalog")), prof,
                    p.workload(workload_id).constraints, licenses, now=now)
    sel = choose(elig, prof, licenses=licenses)
    picks = []
    for pick in sel.picks:
        e = pick.candidate.endpoint
        d = deployment_for(pick, prof, schema=None)
        picks.append({
            "role": pick.role, "model": pick.model.id, "name": pick.model.name,
            "host": e.provider, "precision": e.precision, "context": e.context,
            "input_per_mtok": e.input_per_mtok, "output_per_mtok": e.output_per_mtok,
            "monthly_cost": pick.monthly_cost, "monthly_savings": pick.monthly_savings,
            "hypothesis": pick.hypothesis, "reasons": pick.reasons, "risks": pick.risks,
            "evidence": [{"tier": x.tier, "label": x.label, "value": x.value}
                         for x in pick.evidence],
            "deployment": d.model_dump(mode="json", exclude_none=True)})
    return {"current": {"model": prof.incumbent_model, "cost_per_call":
                        prof.incumbent_cost_per_call, "monthly_cost": prof.monthly_cost},
            "eligible": len(elig.eligible), "excluded": elig.by_rule(), "picks": picks,
            "shortfall": sel.shortfall, "warnings": warnings + staleness(cat, now)}


def use_models(root: Path, chosen: list[dict]) -> dict:
    """Replace the candidate deployments with the chosen ones."""
    obs = root / ".observatory"
    keep = [d for d in _deployments(obs) if d["role"] == "incumbent"]
    (obs / "deployments.yaml").write_text(yaml.safe_dump(
        {"version": 1, "deployments": keep + [d | {"role": "candidate"} for d in chosen]},
        sort_keys=False, width=100))
    load_project(obs)
    return project_state(root) or {}


# 5. run and assess ----------------------------------------------------------------------------

_RUNNING: dict[str, dict[str, Any]] = {}


def estimate(root: Path, workload_id: str, budget_usd: float | None) -> dict:
    p = load_project(root / ".observatory")
    plan = build_plan(p, workload_id, split="dev", budget_usd=budget_usd)
    return {"plan": json.loads(plan.model_dump_json()), "requests": plan.requests,
            "typical_usd": plan.typical_usd, "ceiling_usd": plan.ceiling_usd,
            "destinations": sorted({d.destination for d in plan.deployments})}


def start_run(root: Path, workload_id: str, budget_usd: float) -> str:
    p = load_project(root / ".observatory")
    plan = build_plan(p, workload_id, split="dev", budget_usd=budget_usd)
    rid = new_run_id()
    _RUNNING[rid] = {"planned": plan.requests, "error": None, "done": False}

    def work() -> None:
        try:
            run_plan(p, plan, run_id=rid)
        except Exception as e:  # noqa: BLE001 - reported to the app
            _RUNNING[rid]["error"] = str(e)
        _RUNNING[rid]["done"] = True

    threading.Thread(target=work, daemon=True).start()
    return rid


def run_status(root: Path, run_id: str) -> dict:
    state = _RUNNING.get(run_id, {"planned": None, "error": None, "done": True})
    store = Store(root / ".observatory" / "runs" / "observatory.db")
    try:
        trials = store.trials(run_id)
    finally:
        store.close()
    cells: dict[str, dict[str, str]] = {}
    for t in trials:
        if t.status != "sent":
            cells.setdefault(t.deployment_id, {})[t.case_id] = t.status
    p = load_project(root / ".observatory")
    names = {d.id: d.display_name for d in p.deployments}
    return {"run_id": run_id, "planned": state["planned"],
            "finished": sum(len(v) for v in cells.values()), "cells": cells, "names": names,
            "done": state["done"], "error": state["error"]}
