"""The harness profile for a TypeScript or JavaScript workload (M6.2).

The same questions as the Python profile, answered from the tree-sitter syntax tree: who calls
the entry, the answer's schema (a zod object when the code has one), null checks, what a
malformed answer does, fallbacks in a catch, and retries and side effects through callers.
"""

from tree_sitter import Node

from observatory.discovery.harness import unknowns
from observatory.discovery.inventory import Caller, Fact, Profile
from observatory.discovery.typescript import (
    LOGGERS,
    TsAfter,
    TsEntry,
    TsFound,
    TsFrame,
    TsModule,
    TsScan,
    after_call,
    bind,
    callers,
    cite,
    dotted,
    fname,
    follow,
    frames,
    line,
    model_fact,
    nodes,
    props,
    resolve_const,
    short,
    unwrap,
)

Row = tuple[Caller, TsAfter, TsFrame, Node]


def build(root: str, s: TsScan, e: TsEntry) -> Profile:
    w, f = e.workload, e.found
    here = f"{f.mod.path}:{line(f.call)}"
    inner = frames(e.chain)
    after = after_call(f, inner)
    entry_mod, entry_func, _ = e.chain[0]

    rows: list[Row] = []
    for call, mod, owner in (callers(entry_func, entry_mod, s.modules)
                             if entry_func is not None else []):
        frame = TsFrame(mod, owner)
        used = TsAfter()
        follow(call, frame, used, answer=True)
        passes = bind(entry_func, call, frame) if entry_func is not None else {}
        where = f"{mod.path}:{line(call)}"
        items = [*used.nulls, *used.steps, *used.validation, *used.effects]
        rows.append((Caller(
            path=mod.path, line=line(call), function=fname(owner),
            passes=Fact(value="; ".join(f"{k} = {short(v, 50)}" for k, (v, _) in passes.items())
                        or "nothing", status="observed", cite=[where]),
            uses=Fact(value="; ".join(items) or "not used after the call",
                      status="observed" if items else "inferred",
                      cite=list(dict.fromkeys([*used.null_cites, *used.cites,
                                               *used.validation_cites, *used.effect_cites]))
                      or [where])), used, frame, call))
    callers_ = [r[0] for r in rows]
    upstream = (Fact(value="called by " + ", ".join(f"{c.function or '(module level)'} "
                                                     f"({c.path}:{c.line})" for c in callers_),
                     status="observed", cite=[f"{c.path}:{c.line}" for c in callers_])
                if callers_ else
                Fact(value=f"{w.entry} is not called by production code in this repo; its "
                           "inputs come from outside this repo (a CLI, server, job or another "
                           "service)", status="unknown", cite=[f"{w.path}:{w.line}"]))
    schema = schema_fact(f, after, s, here)
    pairs = chain_pairs(inner, f.call) + [(fr, c) for _, _, fr, c in rows]
    retries = retries_fact(w.call.retries, rows)
    return Profile(root=root, workload=w, upstream=upstream, callers=callers_, schema=schema,
                   null_handling=null_fact(w.entry, after, rows, here),
                   on_bad_output=bad_output_fact(f, after, w.entry, pairs, s, here),
                   fallback=fallback_fact(pairs, s, here), retries=retries,
                   side_effects=effects_fact(w.call.side_effects, rows),
                   unknowns=unknowns(w, upstream, schema, retries))


def chain_pairs(inner: TsFrame, call: Node) -> list[tuple[TsFrame, Node]]:
    out = [(inner, call)]
    frame = inner
    while frame.caller is not None:
        call, frame = frame.caller
        out.append((frame, call))
    return out


def zod_object(n: Node) -> Node | None:
    """The object literal inside z.object({...}), through chained calls like .strict()."""
    for x in nodes(n):
        if x.type == "call_expression":
            fn = x.child_by_field_name("function")
            name = dotted(fn) if fn is not None else None
            if name and name.endswith("object"):
                args = x.child_by_field_name("arguments")
                first = args.named_children[0] if args is not None and args.named_children \
                    else None
                if first is not None and unwrap(first).type == "object":
                    return unwrap(first)
    return None


def schema_fact(f: TsFound, after: TsAfter, s: TsScan, here: str) -> Fact:
    names = [name for name, _ in after.validators]
    obj = props(_first_object(f.call))
    for key in ("schema", "response_format", "text"):
        if key in obj:
            names = [txt for txt in (_identifiers(obj[key])) if txt] + names
    for name, mod in [*after.validators, *((n, f.mod) for n in names)]:
        if not name:
            continue
        const = resolve_const(name.split(".")[0], mod, s.modules)
        if const is None:
            continue
        m, decl = const
        value = decl.child_by_field_name("value")
        fields = zod_object(value) if value is not None else None
        if fields is None:
            continue
        text = ", ".join(f"{k}: {short(v, 40)}" for k, v in props(fields).items())
        return Fact(value=f"{name.split('.')[0]}: {text}", status="observed",
                    cite=[cite(m.path, decl)])
    reads = [step[len("reads "):] for step in after.steps if step.startswith("reads ")]
    if reads:
        return Fact(value=f"fields read: {', '.join(reads)}", status="inferred",
                    cite=after.cites,
                    note="no schema in code: these are only the fields the code reads; the "
                         "prompt may describe the full shape")
    if "parsed as JSON" in after.steps:
        return Fact(value="JSON (parsed); fields unknown", status="unknown", cite=after.cites)
    return Fact(value="free text: no structured format requested or parsed",
                status="observed", cite=[here])


def _first_object(call: Node) -> Node | None:
    args = call.child_by_field_name("arguments")
    if args is None or not args.named_children:
        return None
    first = unwrap(args.named_children[0])
    return first if first.type == "object" else None


def _identifiers(n: Node) -> list[str]:
    return [x.text.decode() for x in nodes(n) if x.type == "identifier" and x.text]


def try_around(frame: TsFrame, call: Node) -> Node | None:
    scope = frame.func if frame.func is not None else frame.mod.root
    best = None
    for n in nodes(scope):
        if n.type == "try_statement":
            body = n.child_by_field_name("body")
            if body is not None and body.start_byte <= call.start_byte < body.end_byte \
                    and n.child_by_field_name("handler") is not None:
                best = n
    return best


def handler_text(handler: Node, mod: TsModule, s: TsScan) -> tuple[str, list[str]]:
    param = handler.child_by_field_name("parameter")
    exc = f"an error ({param.text.decode()})" if param is not None and param.text else "an error"
    acts: list[str] = []
    cites = [cite(mod.path, handler)]
    for backups in s.fallbacks.values():
        for b in backups:
            if handler.start_byte <= b.call.start_byte < handler.end_byte:
                where = f"{b.mod.path}:{line(b.call)}"
                model = model_fact(props(_first_object(b.call)).get("model"),
                                   TsFrame(b.mod, b.func), where, s.modules)
                acts.append(f"calls {model.value} ({where})")
                cites.append(where)
    for n in nodes(handler):
        if n.type == "call_expression":
            fn = n.child_by_field_name("function")
            if (dotted(fn) or "").split(".")[0] in LOGGERS:  # type: ignore[arg-type]
                acts.append("logs")
        elif n.type == "throw_statement":
            acts.append("re-throws")
        elif n.type == "return_statement":
            value = n.named_children[0] if n.named_children else None
            acts.append(f"returns {short(value, 40) if value is not None else 'undefined'}")
    acts = list(dict.fromkeys(acts)) or ["continues"]
    return f"on {exc}, " + " and ".join(acts), cites


def fallback_fact(pairs: list[tuple[TsFrame, Node]], s: TsScan, here: str) -> Fact:
    texts: list[str] = []
    cites: list[str] = []
    for i, (frame, call) in enumerate(pairs):
        t = try_around(frame, call)
        if t is None:
            continue
        text, where = handler_text(t.child_by_field_name("handler"), frame.mod, s)  # type: ignore[arg-type]
        who = fname(frame.func) or "module level"
        texts.append(text if i == 0 else f"{who}: {text}")
        cites += where
    if not texts:
        return Fact(value="none: errors from the call propagate to the caller",
                    status="observed", cite=[here])
    return Fact(value="; ".join(texts), status="observed", cite=list(dict.fromkeys(cites)))


def bad_output_fact(f: TsFound, after: TsAfter, entry: str,
                    pairs: list[tuple[TsFrame, Node]], s: TsScan, here: str) -> Fact:
    risks = []
    if "parsed as JSON" in after.steps:
        risks.append("raises if the answer is not JSON")
    for v in after.validation:
        name = v.removeprefix("validated with ")
        risks.append(f"{name} throws if it does not match the schema"
                     if not name.endswith("safeParse") else
                     f"{name} returns a failure if it does not match the schema")
    if not risks:
        return Fact(value="used as is: a malformed answer is passed on, not rejected",
                    status="inferred", cite=after.cites or [here])
    parse_lines = {int(c.rsplit(":", 1)[1].split("-")[0]) for c in after.cites
                   + after.validation_cites}
    for frame, call in pairs:
        t = try_around(frame, call)
        if t is None:
            continue
        body = t.child_by_field_name("body")
        inside = body is not None and any(
            body.start_point[0] + 1 <= ln <= body.end_point[0] + 1 for ln in parse_lines)
        if inside or frame is not pairs[0][0]:
            text, where = handler_text(t.child_by_field_name("handler"), frame.mod, s)  # type: ignore[arg-type]
            who = fname(frame.func) or "module level"
            return Fact(value=f"{' and '.join(risks)}; {who} catches it: {text}",
                        status="observed", cite=list(dict.fromkeys(after.cites + where)))
    return Fact(value=f"{' and '.join(risks)}; nothing catches it in {entry} or its callers",
                status="observed",
                cite=list(dict.fromkeys(after.cites + after.validation_cites)) or [here])


def null_fact(entry: str, after: TsAfter, rows: list[Row], here: str) -> Fact:
    texts = [f"{entry} {n}" for n in after.nulls]
    cites = list(after.null_cites)
    for c, used, _, _ in rows:
        texts += [f"{c.function or '(module level)'} {n}" for n in used.nulls]
        cites += used.null_cites
    if texts:
        return Fact(value="; ".join(texts), status="observed", cite=list(dict.fromkeys(cites)))
    return Fact(value="none: no code checks for a missing or null answer", status="observed",
                cite=[here], note=f"checked in {entry}, its wrappers and its callers")


def retries_fact(own: Fact, rows: list[Row]) -> Fact:
    texts = [own.value] if own.status != "unknown" else []
    cites = list(own.cite) if texts else []
    for _, _, frame, call in rows:
        if frame.func is None:
            continue
        for n in nodes(frame.func):
            if n.type in ("for_statement", "while_statement", "do_statement") and \
                    n.start_byte <= call.start_byte < n.end_byte:
                texts.append(f"{fname(frame.func)} calls it inside a loop")
                cites.append(cite(frame.mod.path, n))
                break
    if not texts:
        return Fact(value="none found in the call's function, its wrappers or its callers",
                    status=own.status, cite=own.cite,
                    note="the SDK client may retry by default; its wrappers and callers in "
                         "this repo add no retries")
    return Fact(value="; ".join(texts), status="observed", cite=cites)


def effects_fact(own: Fact, rows: list[Row]) -> Fact:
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
