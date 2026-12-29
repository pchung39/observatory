"""The harness profile (M6.2): one workload followed upstream and downstream.

Upstream: who calls the entry function and what they pass. Downstream: what the code expects
of the answer (its schema), how it treats a missing or malformed answer, what stands in when
the call fails, and what retries or side effects surround it. Read-only, like discovery: the
facts come from the syntax tree, each observed, inferred or unknown, with citations.
"""

import ast
from pathlib import Path

from observatory.discovery.inventory import Caller, Fact, Profile, Workload
from observatory.discovery.python import (
    After,
    Found,
    Frame,
    Module,
    after_call,
    bind,
    cite,
    dotted,
    follow,
    model_fact,
    unparse,
)
from observatory.discovery.scan import Entry, Scan, callers, frames, scan

FORMATS = ("response_format", "text_format", "response_model", "output_type")
LOGGERS = ("logging", "logger", "log", "LOG", "LOGGER")


def profile(root: Path, entry: str) -> Profile:
    s = scan(root)
    matches = [e for e in s.entries if e.workload.entry == entry]
    if matches:
        return build(s, matches[0])
    ts = [e for e in s.ts.entries if e.workload.entry == entry] if s.ts is not None else []
    if ts and s.ts is not None:
        from observatory.discovery import harness_ts
        return harness_ts.build(str(s.root), s.ts, ts[0])
    every = [e.workload.entry for e in s.entries] + (
        [e.workload.entry for e in s.ts.entries] if s.ts is not None else [])
    names = ", ".join(sorted(set(every))) or "none"
    raise LookupError(f"no workload with entry {entry!r}; workloads found: {names}")


def build(s: Scan, e: Entry) -> Profile:
    w, f = e.workload, e.found
    here = f"{f.mod.path}:{f.call.lineno}"
    inner = frames(e.chain)
    pairs = chain_pairs(inner, f.call)
    after = after_call(f, inner)
    entry_mod, entry_func, _ = e.chain[0]

    found = callers(entry_func, entry_mod, s.modules) if entry_func is not None else []
    rows: list[tuple[Caller, After, Frame, ast.Call]] = []
    for call, mod, owner in found:
        frame = Frame(mod, owner)
        used = After()
        follow(call, frame, used)
        passes = bind(entry_func, call, frame) if entry_func is not None else {}
        rows.append((Caller(
            path=mod.path, line=call.lineno, function=owner.name if owner else None,
            passes=Fact(value="; ".join(f"{k} = {unparse(v, 50)}" for k, (v, _) in
                                        passes.items()) or "nothing",
                        status="observed", cite=[f"{mod.path}:{call.lineno}"]),
            uses=uses_fact(used, f"{mod.path}:{call.lineno}")), used, frame, call))
    callers_ = [r[0] for r in rows]
    upstream = (Fact(value="called by " + ", ".join(f"{c.function or '(module level)'} "
                                                     f"({c.path}:{c.line})" for c in callers_),
                     status="observed", cite=[f"{c.path}:{c.line}" for c in callers_])
                if callers_ else
                Fact(value=f"{w.entry} is not called by production code in this repo; its "
                           "inputs come from outside this repo (a CLI, server, job or another "
                           "service)", status="unknown", cite=[f"{w.path}:{w.line}"]))

    schema, cls = schema_fact(f, inner, after, s)
    caller_pairs = [(frame, call) for _, _, frame, call in rows]
    fallback = fallback_fact(pairs + caller_pairs, s, here)
    bad = bad_output_fact(f, inner, after, cls, w.entry, caller_pairs, s, here)
    nulls = null_fact(w.entry, after, rows, here)
    retries = retries_fact(w.call.retries, rows)
    effects = effects_fact(w.call.side_effects, rows)
    return Profile(root=str(s.root), workload=w, upstream=upstream, callers=callers_,
                   schema=schema, null_handling=nulls, on_bad_output=bad, fallback=fallback,
                   retries=retries, side_effects=effects,
                   unknowns=unknowns(w, upstream, schema, retries))


def chain_pairs(inner: Frame, call: ast.Call) -> list[tuple[Frame, ast.Call]]:
    """(frame, the call it makes) from the model call up through each wrapper."""
    out = [(inner, call)]
    frame = inner
    while frame.caller is not None:
        call, frame = frame.caller
        out.append((frame, call))
    return out


def uses_fact(used: After, where: str) -> Fact:
    items = [*used.nulls, *used.steps, *used.validation, *used.effects]
    cites = list(dict.fromkeys([*used.null_cites, *used.cites, *used.validation_cites,
                                *used.effect_cites]))
    return Fact(value="; ".join(items) or "not used after the call",
                status="observed" if items else "inferred", cite=cites or [where])


# --- the answer's structure ----------------------------------------------------------------

def resolve(node: ast.expr, frame: Frame) -> tuple[ast.expr, Frame]:
    while isinstance(node, ast.Name) and node.id in frame.bindings:
        node, frame = frame.bindings[node.id]
    return node, frame


def find_class(name: str, mod: Module, modules: dict[str, Module]
               ) -> tuple[Module, ast.ClassDef] | None:
    for node in mod.tree.body:
        if isinstance(node, ast.ClassDef) and node.name == name:
            return mod, node
    target = mod.imports.get(name, ("", 0))[0]
    source, _, attr = target.rpartition(".")
    other = modules.get(source)
    if other is not None and other is not mod:
        return find_class(attr, other, modules)
    return None


def schema_fact(f: Found, frame: Frame, after: After, s: Scan
                ) -> tuple[Fact, str | None]:
    """The answer's structure and, when it is a class, the class name."""
    kwargs = {kw.arg: kw.value for kw in f.call.keywords if kw.arg}
    fmt_cites: list[str] = []
    fmt_text = ""
    for arg in FORMATS:
        if arg not in kwargs:
            continue
        node, fr = resolve(kwargs[arg], frame)
        if isinstance(node, ast.Name):
            hit = find_class(node.id, fr.mod, s.modules)
            if hit is not None:
                mod, cls = hit
                fields = [f"{a.target.id}: {unparse(a.annotation, 40)}" for a in cls.body
                          if isinstance(a, ast.AnnAssign) and isinstance(a.target, ast.Name)]
                return (Fact(value=f"{cls.name}: {', '.join(fields) or 'no fields read'}",
                             status="observed", cite=[cite(mod.path, cls)]), cls.name)
        schema = json_schema(node)
        if schema is not None:
            return (Fact(value="JSON schema: " + unparse(schema, 160), status="observed",
                         cite=[cite(fr.mod.path, schema)]), None)
        fmt_cites.append(cite(fr.mod.path, node))
        fmt_text = unparse(node, 60)
    reads = [step[len("reads "):] for step in after.steps if step.startswith("reads ")]
    if reads:
        head = f"JSON ({fmt_text}); " if fmt_text else ""
        return (Fact(value=f"{head}fields read: {', '.join(reads)}", status="inferred",
                     cite=list(dict.fromkeys(fmt_cites + after.cites)),
                     note="no schema in code: these are only the fields the code reads; the "
                          "prompt may describe the full shape"), None)
    if fmt_text or "parsed as JSON" in after.steps:
        return (Fact(value=f"JSON ({fmt_text or 'parsed'}); fields unknown", status="unknown",
                     cite=fmt_cites or after.cites), None)
    return (Fact(value="free text: no structured format requested or parsed",
                 status="observed", cite=[f"{f.mod.path}:{f.call.lineno}"]), None)


def json_schema(node: ast.expr) -> ast.expr | None:
    """The schema inside {"type": "json_schema", "json_schema": {"schema": {...}}} or similar."""
    if not isinstance(node, ast.Dict):
        return None
    fields = {k.value: v for k, v in zip(node.keys, node.values, strict=True)
              if isinstance(k, ast.Constant)}
    for key in ("json_schema", "schema"):
        if key in fields:
            inner = json_schema(fields[key])
            return inner if inner is not None else fields[key]
    return None


# --- failure: malformed answers, errors, fallbacks -----------------------------------------

def try_around(frame: Frame, call: ast.Call) -> ast.Try | None:
    scope: ast.AST = frame.func if frame.func is not None else frame.mod.tree
    best = None
    for node in ast.walk(scope):
        if isinstance(node, ast.Try) and node.handlers and any(
                n is call for stmt in node.body for n in ast.walk(stmt)):
            if best is None or node.lineno >= best.lineno:
                best = node
    return best


def handler_text(h: ast.ExceptHandler, mod: Module, s: Scan) -> tuple[str, list[str]]:
    exc = unparse(h.type, 40) if h.type is not None else "any error"
    acts: list[str] = []
    cites = [cite(mod.path, h)]
    inside = {id(n) for n in ast.walk(h)}
    for backups in s.fallbacks.values():
        for b in backups:
            if id(b.call) in inside:
                kwargs = {kw.arg: kw.value for kw in b.call.keywords if kw.arg}
                where = f"{b.mod.path}:{b.call.lineno}"
                model = model_fact(kwargs.get("model"), Frame(b.mod, b.func), where, s.modules)
                acts.append(f"calls {model.value} ({where})")
                cites.append(where)
    for n in sorted((n for n in ast.walk(h) if hasattr(n, "lineno")),
                    key=lambda n: (n.lineno, n.col_offset)):
        if isinstance(n, ast.Call) and (dotted(n.func) or "").split(".")[0] in LOGGERS:
            acts.append("logs")
        elif isinstance(n, ast.Raise):
            acts.append("re-raises" if n.exc is None else f"raises {unparse(n.exc, 40)}")
        elif isinstance(n, ast.Return):
            acts.append(f"returns {unparse(n.value, 40) if n.value is not None else 'None'}")
    acts = list(dict.fromkeys(acts)) or ["continues"]
    return f"on {exc}, " + " and ".join(acts), cites


def fallback_fact(pairs: list[tuple[Frame, ast.Call]], s: Scan, here: str) -> Fact:
    texts: list[str] = []
    cites: list[str] = []
    for i, (frame, call) in enumerate(pairs):
        t = try_around(frame, call)
        if t is None:
            continue
        for h in t.handlers:
            text, where = handler_text(h, frame.mod, s)
            who = frame.func.name if frame.func is not None else "module level"
            texts.append(text if i == 0 else f"{who}: {text}")
            cites += where
    if not texts:
        return Fact(value="none: errors from the call propagate to the caller",
                    status="observed", cite=[here])
    return Fact(value="; ".join(texts), status="observed", cite=list(dict.fromkeys(cites)))


def bad_output_fact(f: Found, frame: Frame, after: After, cls: str | None, entry: str,
                    caller_pairs: list[tuple[Frame, ast.Call]], s: Scan, here: str) -> Fact:
    sdk = (f"the SDK parses the answer into {cls}; "
           if cls is not None and f.api.endswith("parse") else "")
    t = try_around(frame, f.call)
    checked = after.cites + after.validation_cites
    parse_lines = {int(c.rsplit(":", 1)[1].split("-")[0]) for c in checked}
    parsed_inside = t is not None and any(
        stmt.lineno <= line <= (stmt.end_lineno or stmt.lineno)
        for stmt in t.body for line in parse_lines)
    if t is not None and (sdk or parsed_inside):
        text, where = handler_text(t.handlers[0], frame.mod, s)
        return Fact(value=f"{sdk}a malformed answer raises, caught at {where[0]}: {text}",
                    status="observed", cite=where)
    risks = []
    if "parsed as JSON" in after.steps:
        risks.append("raises if the answer is not JSON")
    risks += [f"{v.removeprefix('validated with ')} raises if it does not match the schema"
              for v in after.validation]
    keys = [step[len("reads "):] for step in after.steps if step.startswith("reads ")]
    if keys:
        risks.append(f"raises KeyError if it lacks {', '.join(keys)}")
    if risks:
        caught = [(fr, c) for fr, c in caller_pairs if try_around(fr, c) is not None]
        if caught:
            fr, c = caught[0]
            text, where = handler_text(try_around(fr, c).handlers[0], fr.mod, s)  # type: ignore[union-attr]
            who = fr.func.name if fr.func is not None else "module level"
            return Fact(value=f"{' and '.join(risks)}; {who} catches it: {text}",
                        status="observed", cite=list(dict.fromkeys(checked + where)))
        return Fact(value=f"{' and '.join(risks)}; nothing catches it in {entry} or its callers",
                    status="observed", cite=list(dict.fromkeys(checked)) or [here])
    if sdk:
        return Fact(value=f"{sdk}a parse error propagates to the caller", status="observed",
                    cite=[here])
    return Fact(value="used as is: a malformed answer is passed on, not rejected",
                status="inferred", cite=after.cites or [here])


def null_fact(entry: str, after: After, rows: list[tuple[Caller, After, Frame, ast.Call]],
              here: str) -> Fact:
    texts = [f"{entry} {n}" for n in after.nulls]
    cites = list(after.null_cites)
    for c, used, _, _ in rows:
        texts += [f"{c.function or '(module level)'} {n}" for n in used.nulls]
        cites += used.null_cites
    if texts:
        return Fact(value="; ".join(texts), status="observed", cite=list(dict.fromkeys(cites)))
    return Fact(value="none: no code checks for a missing or null answer", status="observed",
                cite=[here], note=f"checked in {entry}, its wrappers and its callers")


def retries_fact(own: Fact, rows: list[tuple[Caller, After, Frame, ast.Call]]) -> Fact:
    texts: list[str] = []
    cites: list[str] = []
    if own.status != "unknown":
        texts.append(own.value)
        cites += own.cite
    for _, _, frame, call in rows:
        if frame.func is None:
            continue
        for d in frame.func.decorator_list:
            text = unparse(d, 60)
            if "retry" in text.lower() or "backoff" in text.lower():
                texts.append(f"@{text} on {frame.func.name}")
                cites.append(cite(frame.mod.path, d))
        for node in ast.walk(frame.func):
            if isinstance(node, (ast.For, ast.While)) and any(n is call for n in ast.walk(node)):
                texts.append(f"{frame.func.name} calls it inside a loop")
                cites.append(cite(frame.mod.path, node))
    if not texts:
        return Fact(value="none found in the call's function, its wrappers or its callers",
                    status=own.status, cite=own.cite,
                    note="the SDK client may retry by default; its wrappers and callers in "
                         "this repo add no retries")
    return Fact(value="; ".join(texts), status="observed", cite=cites)


def effects_fact(own: Fact, rows: list[tuple[Caller, After, Frame, ast.Call]]) -> Fact:
    texts = [own.value] if not own.value.startswith("none") else []
    cites = list(own.cite) if texts else []
    for c, used, _, _ in rows:
        texts += [f"{e} in {c.function or '(module level)'}" for e in used.effects]
        cites += used.effect_cites
    if texts:
        return Fact(value="; ".join(texts), status="observed", cite=cites)
    return Fact(value="none in the call's function, its wrappers or its callers",
                status="observed", cite=own.cite,
                note="code outside this repo that receives the answer is not checked")


def unknowns(w: Workload, upstream: Fact, schema: Fact, retries: Fact) -> list[str]:
    out: list[str] = []
    c = w.call
    for label, fact in (("the runtime model", c.model), ("the provider", c.provider),
                        ("the prompt", c.prompt), ("the inputs", c.inputs),
                        ("retries", retries)):
        if fact.status == "unknown":
            out.append(f"{label}: {fact.note or fact.value}")
    if upstream.status == "unknown":
        out.append(f"who calls {w.entry}, and with what inputs")
    if schema.status != "observed":
        out.append("the full answer schema: only what the code reads is known")
    out.append("production traffic, cost and the real mix of inputs: not in the code")
    return out
