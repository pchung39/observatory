"""One read-only pass over a repo: parse, find model calls, group them into workloads.

`scan` is shared by `discover` (the inventory) and `profile` (one workload in depth).
"""

import ast
import re
from dataclasses import dataclass, field
from pathlib import Path

from observatory.discovery import typescript
from observatory.discovery.inventory import Fact, Inventory, Workload, reaches
from observatory.discovery.python import (
    Found,
    Frame,
    Module,
    Modules,
    bind,
    call_site,
    find_calls,
    load,
    possible,
    unreached,
)
from observatory.discovery.shared import (
    Call,
    above,
    calls_of,
    flow,
    handed_around,
    is_shared,
    passed,
    prompts,
)
from observatory.discovery.walk import PYTHON, Walk, walk

Func = ast.FunctionDef | ast.AsyncFunctionDef
Link = tuple[Module, Func | None, ast.Call | None]  # a function, and the call that reached it
MAX_DEPTH = 5


@dataclass
class Chain:
    links: list[Link]  # the job first, the function that calls the model last
    shared: int | None = None  # the first of them that only passes the prompt along
    unsure: int = 0  # calls that may be of a shared function, when none surely is
    loose: bool = False  # ends at a shared function that the code hands around as a value


@dataclass
class Entry:
    workload: Workload
    found: Found
    path: Chain

    @property
    def chain(self) -> list[Link]:
        return self.path.links

    @property
    def asked(self) -> ast.Call:
        """The call that holds the prompt: the one into a shared function, or the model call."""
        i = self.path.shared
        link = self.path.links[i][2] if i is not None else None
        return link if link is not None else self.found.call

    @property
    def site(self) -> tuple[str, int]:
        """Where the app asks: file and line."""
        i = self.path.shared
        mod = self.path.links[i - 1][0] if i else self.found.mod
        return mod.path, self.asked.lineno


@dataclass
class Scan:
    root: Path
    walk: Walk
    modules: Modules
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
    modules = Modules(modules.values())
    repo_sdks = {p for m in modules.values() for p in m.sdk_imports()}
    found = [f for m in modules.values() for f in find_calls(m, modules, repo_sdks)]
    s = Scan(root, w, modules, found, notes=notes)
    s.fallbacks = fallbacks(found)
    backups = {id(b.call) for bs in s.fallbacks.values() for b in bs}
    for f in found:
        if f.mod.kind != "production" or f.provider is None or id(f.call) in backups:
            continue
        for path in chains(f, modules):
            s.entries.append(Entry(workload(f, path, modules, w.data), f, path))
    s.entries = one_each(s.entries)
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


def callers(func: Func, mod: Module, modules: Modules) -> list[Call]:
    """Production calls of `func` anywhere in the repo, following imports and classes."""
    return calls_of(func, mod, modules)[0]


def chains(f: Found, modules: Modules) -> list[Chain]:
    """Paths from each job down to the model call. A function that only passes a prompt along is
    not a job: each of its callers is, up through as many shared functions as there are. A
    private helper with one caller folds into that caller."""
    def climb(mod: Module, func: Func | None, prompt: list[ast.expr], below: list[Link],
              asks: int, settled: bool, seen: set[int]) -> list[Chain]:
        size = len(below) + 1
        here = Chain([(mod, func, None), *below], size - asks if asks else None)
        if func is None or size > MAX_DEPTH or id(func) in seen:
            return [here]
        into = flow(prompt, mod, func, modules)
        sure, maybe = calls_of(func, mod, modules)
        callers = above(func, into, modules)
        passes = not settled and is_shared(into, callers)
        if not passes and not (func.name.startswith("_") and len(sure) == 1):
            if into.params and not into.own and not settled:
                here.unsure = len(maybe)
                here.loose = any(c.loose for c in callers) or not sure and (
                    func.name == "__call__" or handed_around(func, modules))
            return [here]
        found = [c for call, cmod, cfunc in sure for c in climb(
            cmod, cfunc, passed(func, call, into), [(mod, func, call), *below],
            size if passes else asks, not passes and (settled or into.own), seen | {id(func)})]
        if passes and any(c.loose for c in found):
            here.loose = True  # some callers only pass it along too, to who knows where
            return [*(c for c in found if not c.loose), here]
        return found

    return climb(f.mod, f.func, prompts(f.call, f.func), [], 0, False, set())


def reached(c: Chain, f: Found) -> bool:
    """Whether this path can happen: no step is on the side of an if its caller never takes."""
    call, frame = f.call, frames(c.links)
    while True:
        if frame.func is not None and id(call) in unreached(frame.func, frame):
            return False
        if frame.caller is None:
            return True
        call, frame = frame.caller


def one_each(entries: list[Entry]) -> list[Entry]:
    """One entry per job. A shared function that can reach several providers, or that has one
    call for streaming and one without, gives several paths to the same job."""
    jobs: dict[int, list[Entry]] = {}
    for e in entries:
        jobs.setdefault(id(e.asked), []).append(e)
    out = []
    for same in jobs.values():
        live = [e for e in same if reached(e.path, e.found)] or same
        first = live[0]
        first.workload = reaches(first.workload, [e.workload for e in live[1:]])
        out.append(first)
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


def workload(f: Found, path: Chain, modules: dict[str, Module],
             data: dict[str, int]) -> Workload:
    chain = path.links
    entry_mod, entry_func, _ = chain[0]
    entry = entry_func.name if entry_func is not None else "(module level)"
    site = call_site(f, frames(chain), modules)
    i = path.shared
    asked = f"{chain[i - 1][0].path}:{chain[i][2].lineno}" if i else None  # type: ignore[union-attr]
    return Workload(
        name=entry.strip("_").replace("_", "-") or Path(entry_mod.path).stem,
        entry=entry, path=entry_mod.path,
        line=entry_func.lineno if entry_func is not None else f.call.lineno,
        call=site, via=[fn.name for _, fn, _ in chain[1:] if fn is not None],
        asked=asked,
        passes_on=path.loose or path.unsure > 0, maybe_used=path.unsure,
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
