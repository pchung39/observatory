"""One read-only pass over a repo: parse, find model calls, group them into workloads.

`scan` is shared by `discover` (the inventory) and `profile` (one workload in depth).
"""

import ast
import re
from dataclasses import dataclass, field
from pathlib import Path

from observatory.discovery import typescript
from observatory.discovery.inventory import Fact, Inventory, Workload
from observatory.discovery.python import (
    PROMPT_ARGS,
    Found,
    Frame,
    Module,
    bind,
    call_site,
    dotted,
    enclosing,
    find_calls,
    load,
    possible,
)
from observatory.discovery.walk import PYTHON, Walk, walk

Func = ast.FunctionDef | ast.AsyncFunctionDef
Link = tuple[Module, Func | None, ast.Call | None]  # a function, and the call that reached it
MAX_DEPTH = 5


@dataclass
class Entry:
    workload: Workload
    found: Found
    chain: list[Link]


@dataclass
class Scan:
    root: Path
    walk: Walk
    modules: dict[str, Module]
    found: list[Found]
    entries: list[Entry] = field(default_factory=list)
    fallbacks: dict[int, list[Found]] = field(default_factory=dict)  # id(call) -> fallbacks
    notes: list[str] = field(default_factory=list)
    ts: typescript.TsScan | None = None

    @property
    def files_read(self) -> list[str]:
        ts = list(self.ts.modules) if self.ts is not None else []
        return sorted([m.path for m in self.modules.values()] + ts)


def scan(root: Path) -> Scan:
    root = root.resolve()
    w = walk(root)
    notes: list[str] = []
    modules: dict[str, Module] = {}
    for rel in (f for f in w.files if Path(f).suffix in PYTHON):
        try:
            mod = load(root, rel)
        except (SyntaxError, ValueError) as e:
            line = f" (line {e.lineno})" if isinstance(e, SyntaxError) and e.lineno else ""
            notes.append(f"{rel} could not be parsed{line}; its calls are not in this inventory")
            continue
        modules[mod.name] = mod
    repo_sdks = {p for m in modules.values() for p in m.sdk_imports()}
    found = [f for m in modules.values() for f in find_calls(m, modules, repo_sdks)]
    s = Scan(root, w, modules, found, notes=notes)
    s.fallbacks = fallbacks(found)
    backups = {id(b.call) for bs in s.fallbacks.values() for b in bs}
    for f in found:
        if f.mod.kind != "production" or f.provider is None or id(f.call) in backups:
            continue
        for chain in chains(f.mod, f.func, f, modules, set()):
            s.entries.append(Entry(workload(f, chain, modules, w.data), f, chain))
    ts_files = [f for f in w.files if Path(f).suffix not in PYTHON]
    if ts_files:
        s.ts = typescript.scan(root, ts_files, lambda entry, ts_modules: evidence(
            entry, {**modules, **ts_modules}, w.data))
        s.notes += s.ts.notes
    return s


def fallbacks(found: list[Found]) -> dict[int, list[Found]]:
    """Model calls made in an `except` whose `try` makes another model call: id(primary) ->
    the calls that stand in for it. A fallback is part of its primary's workload."""
    out: dict[int, list[Found]] = {}
    by_mod: dict[str, list[Found]] = {}
    for f in found:
        by_mod.setdefault(f.mod.path, []).append(f)
    for fs in by_mod.values():
        for node in ast.walk(fs[0].mod.tree):
            if not isinstance(node, ast.Try):
                continue
            inside = {id(n) for stmt in node.body for n in ast.walk(stmt)}
            primary = [f for f in fs if id(f.call) in inside]
            if not primary:
                continue
            handled = {id(n) for h in node.handlers for n in ast.walk(h)}
            backup = [f for f in fs if id(f.call) in handled]
            if backup:
                out.setdefault(id(primary[0].call), []).extend(backup)
    return out


def discover(root: Path) -> Inventory:
    s = scan(root)
    modules = s.modules
    notes = list(s.notes)
    workloads = [e.workload for e in s.entries]
    other = [call_site(f, Frame(f.mod, f.func), modules) for f in s.found
             if f.mod.kind != "production"]
    maybe = [possible(f) for f in s.found if f.mod.kind == "production" and f.provider is None]
    if s.ts is not None:
        t = s.ts
        workloads += [e.workload for e in t.entries]
        other += [typescript.call_site(f, typescript.TsFrame(f.mod, f.func), t.modules)
                  for f in t.found if f.mod.kind != "production"]
        maybe += [typescript.possible(f) for f in t.found
                  if f.mod.kind == "production" and f.provider is None]
    count = len(s.files_read)

    if not workloads and not maybe and other:
        notes.append(f"No production model calls found; {len(other)} call"
                     f"{'s' if len(other) != 1 else ''} in tests, mocks or examples "
                     "listed separately.")
    elif not workloads and not maybe:
        notes.append(f"No supported model calls found in {count} source file"
                     f"{'s' if count != 1 else ''}. Discovery reads Python, TypeScript and "
                     "JavaScript for now (OpenAI, Anthropic, Gemini, Mistral, Groq, Together, "
                     "Ollama and others, plus LiteLLM and the Vercel AI SDK); other languages "
                     "are not read yet.")
    return Inventory(root=str(s.root), files_read=s.files_read,
                     skipped=s.walk.skipped, data=s.walk.data,
                     workloads=sorted(workloads, key=lambda x: (x.path, x.line, x.entry)),
                     other_calls=sorted(other, key=lambda c: (c.path, c.line)),
                     possible=sorted(maybe, key=lambda p: (p.path, p.line)), notes=notes)


def callers(func: Func, mod: Module, modules: dict[str, Module]
            ) -> list[tuple[ast.Call, Module, Func | None]]:
    """Production calls of `func` anywhere in the repo, by name, following imports."""
    out = []
    for m in modules.values():
        if m.kind != "production":
            continue
        owners = enclosing(m)
        for node in ast.walk(m.tree):
            if not isinstance(node, ast.Call):
                continue
            name = dotted(node.func)
            if name is None or name.rpartition(".")[2] != func.name:
                continue
            head = name.split(".")[0]
            local = m is mod and (name == func.name or head in ("self", "cls"))
            imported = m.imports.get(head, ("", 0))[0] in (f"{mod.name}.{func.name}", mod.name)
            owner = owners.get(id(node))
            if (local or imported) and owner is not func:
                out.append((node, m, owner))
    return out


def generic_wrapper(f: Found, func: Func | None) -> bool:
    """The function takes the whole prompt from its caller (messages=messages)."""
    if func is None:
        return False
    params = {a.arg for a in [*func.args.posonlyargs, *func.args.args, *func.args.kwonlyargs]}
    return any(kw.arg in PROMPT_ARGS and isinstance(kw.value, ast.Name) and kw.value.id in params
               for kw in f.call.keywords)


def chains(mod: Module, func: Func | None, f: Found, modules: dict[str, Module],
           seen: set[int], depth: int = 0) -> list[list[Link]]:
    """Paths from each entry function down to `func`. A generic wrapper is a workload for
    each of its callers; a private helper with one caller folds into that caller."""
    if func is None or depth >= MAX_DEPTH or id(func) in seen:
        return [[(mod, func, None)]]
    found = callers(func, mod, modules)
    wrapper = generic_wrapper(f, func) if depth == 0 else False
    private = func.name.startswith("_") and len(found) == 1
    if not found or not (wrapper or private):
        return [[(mod, func, None)]]
    out = []
    for call, cmod, cfunc in found:
        for path in chains(cmod, cfunc, f, modules, seen | {id(func)}, depth + 1):
            out.append([*path, (mod, func, call)])
    return out


def frames(chain: list[Link]) -> Frame:
    """The innermost frame, with every parameter bound to what its caller passed."""
    outer: Frame | None = None
    for mod, func, call in chain:
        if outer is None or call is None or func is None:
            outer = Frame(mod, func)
            continue
        outer.upto = call.lineno
        outer = Frame(mod, func, bindings=bind(func, call, outer), caller=(call, outer))
    assert outer is not None
    return outer


def workload(f: Found, chain: list[Link], modules: dict[str, Module],
             data: dict[str, int]) -> Workload:
    entry_mod, entry_func, _ = chain[0]
    entry = entry_func.name if entry_func is not None else "(module level)"
    site = call_site(f, frames(chain), modules)
    return Workload(
        name=entry.strip("_").replace("_", "-") or Path(entry_mod.path).stem,
        entry=entry, path=entry_mod.path,
        line=entry_func.lineno if entry_func is not None else f.call.lineno,
        call=site, via=[fn.name for _, fn, _ in chain[1:] if fn is not None],
        evidence=evidence(entry, modules, data))


def evidence(entry: str, modules: dict[str, Module], data: dict[str, int]) -> list[Fact]:
    out: list[Fact] = []
    pattern = re.compile(rf"\b{re.escape(entry)}\b")
    for m in sorted(modules.values(), key=lambda x: x.path):
        if m.kind != "test":
            continue
        for i, line in enumerate(m.source.splitlines(), start=1):
            if pattern.search(line):
                out.append(Fact(value=f"{m.path} references {entry}", status="observed",
                                cite=[f"{m.path}:{i}"],
                                note="a test may hold expected answers; read it to see"))
                break
    if not out:
        out.append(Fact(value=f"no tests reference {entry}", status="observed"))
    for folder, n in sorted(data.items()):
        out.append(Fact(value=f"{folder}/ ({n} file{'s' if n != 1 else ''}, not read)",
                        status="inferred",
                        note="may hold example inputs; open it only with the developer's "
                             "approval"))
    return out
