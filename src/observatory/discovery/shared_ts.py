"""Which functions only pass a prompt along, and who calls them (TypeScript and JavaScript).

The same rules as shared.py: a function with no instructions of its own is not a job, and the
jobs are its callers.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field

from tree_sitter import Node

from observatory.discovery import typescript as ts
from observatory.discovery.shared import FILLS, Above, Flow, keeps_text, words

Call = tuple[Node, "ts.TsModule", Node | None]  # a call, its file and the function it is in
Class = tuple["ts.TsModule", str]
NAMES = ("identifier", "shorthand_property_identifier")
CLASSES = ("class_declaration", "abstract_class_declaration", "class", "interface_declaration")
TEXT = ("content", "text", "parts")


def kid(n: Node | None, name: str) -> Node | None:
    return n.child_by_field_name(name) if n is not None else None


def call_args(call: Node) -> list[Node]:
    args = kid(call, "arguments")
    return [a for a in args.named_children if a.type != "comment"] if args is not None else []


# --- what reaches the prompt ---------------------------------------------------------------

def _puts(func: Node) -> Iterator[tuple[str, Node]]:
    """(name, value) for everything this function puts in a local name."""
    for n in ts.nodes(func):
        target = value = None
        if n.type == "variable_declarator":
            target, value = kid(n, "name"), kid(n, "value")
        elif n.type in ("assignment_expression", "augmented_assignment_expression"):
            target, value = kid(n, "left"), kid(n, "right")
        elif n.type == "for_in_statement":
            target, value = kid(n, "left"), kid(n, "right")
        elif n.type == "call_expression":
            fn = kid(n, "function")
            if fn is not None and fn.type == "member_expression" and ts.txt(
                    kid(fn, "property")) in ("push", "unshift"):  # type: ignore[arg-type]
                target = kid(fn, "object")
                for a in call_args(n):
                    if target is not None and target.type == "identifier":
                        yield ts.txt(target), a
            continue
        if target is None or value is None:
            continue
        if target.type == "identifier":
            yield ts.txt(target), value
        elif target.type in ("object_pattern", "array_pattern"):
            for x in ts.nodes(target):
                if x.type in ("identifier", "shorthand_property_identifier_pattern"):
                    yield ts.txt(x), value


class _Tracer:
    def __init__(self, modules: dict[str, "ts.TsModule"]) -> None:
        self.modules = modules
        self.out = Flow()
        self.seen: set[tuple[str, int, str]] = set()

    def see(self, n: Node | None, mod: "ts.TsModule", func: Node | None, depth: int = 0) -> None:
        if n is None or depth > 25:
            return
        n = ts.unwrap(n)
        again: list[Node | None] = []
        if n.type in ("string", "template_string"):
            for c in n.named_children:
                if c.type == "string_fragment":
                    self.out.words += words(ts.txt(c))
                elif c.type == "template_substitution":
                    again += c.named_children
        elif n.type in NAMES:
            self.name(ts.txt(n), mod, func, depth)
        elif n.type == "member_expression":
            self.member(n, mod, func, depth)
        elif n.type == "call_expression":
            self.call(n, mod, func, depth)
        elif n.type == "object":
            fields = ts.props(n)
            text = [fields[k] for k in TEXT if k in fields]
            self.out.built |= "role" in fields
            again = [*text] if text or "role" in fields else [*fields.values()]
            again += [c for c in n.named_children if c.type == "spread_element" and not text]
        elif n.type in ("array", "spread_element"):
            again = [*n.named_children]
        elif n.type == "ternary_expression":
            again = [kid(n, "consequence"), kid(n, "alternative")]
        elif n.type == "binary_expression":
            op = kid(n, "operator")
            if op is not None and ts.txt(op) in ("+", "??", "||", "&&"):
                again = [kid(n, "left"), kid(n, "right")]
        elif n.type == "subscript_expression":
            again = [kid(n, "object")]
        elif n.type in ts.FUNC_TYPES:  # messages.map((m) => ({ role: m.role, … }))
            again = [*_returns(n)]
        for x in again:
            self.see(x, mod, func, depth + 1)

    def name(self, name: str, mod: "ts.TsModule", func: Node | None, depth: int) -> None:
        key = (mod.path, func.start_byte if func is not None else -1, name)
        if key in self.seen:
            return
        self.seen.add(key)
        given = [v for k, v in _puts(func) if k == name] if func is not None else []
        if func is not None and name in ts.param_names(func):
            self.out.params.add(name)
        elif not given:
            const = ts.resolve_const(name, mod, self.modules)
            if const is not None:
                self.see(kid(const[1], "value"), const[0], None, depth + 1)
            elif name in mod.imports:
                self.out.unknown = True
        for v in given:
            self.see(v, mod, func, depth + 1)

    def member(self, n: Node, mod: "ts.TsModule", func: Node | None, depth: int) -> None:
        root: Node | None = n
        while root is not None and root.type in ("member_expression", "subscript_expression",
                                                 "non_null_expression"):
            root = kid(root, "object") or (root.named_children[0] if root.named_children else None)
        if root is not None and root.type == "this":
            self.out.unknown = True  # a setting of the object
        else:
            self.see(root, mod, func, depth + 1)

    def call(self, n: Node, mod: "ts.TsModule", func: Node | None, depth: int) -> None:
        fn, values = kid(n, "function"), call_args(n)
        hit = resolve_function(fn, mod, self.modules) if fn is not None else None
        if hit is not None and depth < 8:
            helper_mod, helper = hit
            inner = _Tracer(self.modules)
            inner.seen = self.seen
            for r in _returns(helper):
                inner.see(r, helper_mod, helper, depth + 1)
            self.out.words += inner.out.words
            self.out.unknown |= inner.out.unknown
            self.out.built |= inner.out.built
            passed = arguments(helper, n)
            for v in ([passed[p] for p in inner.out.params if p in passed]
                      if inner.out.params else values):
                self.see(v, mod, func, depth + 1)
            return
        plain = [v for v in values if ts.string_value(v) is None]
        if fn is not None and fn.type == "member_expression":
            on, method = kid(fn, "object"), ts.txt(kid(fn, "property"))  # type: ignore[arg-type]
            head = (ts.dotted(on) or "").split(".")[0] if on is not None else ""
            if head not in mod.imports or method in FILLS or ts.resolve_const(
                    head, mod, self.modules) is not None:
                self.see(on, mod, func, depth + 1)
            values = plain
        elif not plain and fn is not None and ts.txt(fn) in mod.imports:
            self.out.unknown = True  # loadPrompt("triage")
        before = self.out.words
        for v in values:
            self.see(v, mod, func, depth + 1)
        if not keeps_text((ts.txt(fn) if fn is not None else "").rpartition(".")[2]):
            self.out.words = before


def _returns(func: Node) -> Iterator[Node]:
    body = kid(func, "body")
    if body is not None and body.type != "statement_block":
        yield body  # (x) => x
    elif body is not None:
        stack = list(body.children)
        while stack:
            n = stack.pop(0)
            if n.type == "return_statement":
                yield from n.named_children[:1]
            elif n.type not in ts.FUNC_TYPES:
                stack += n.children


def arguments(func: Node, call: Node) -> dict[str, Node]:
    """What a call passes for each parameter, also for `ask({ prompt, model })`."""
    given = call_args(call)
    out = {}
    for name, (i, key) in ts.param_slots(func).items():
        if i < len(given):
            arg = ts.unwrap(given[i])
            value = arg if key is None else ts.props(arg).get(key)
            if value is not None:
                out[name] = value
    return out


def flow(values: list[Node], mod: "ts.TsModule", func: Node | None,
         modules: dict[str, "ts.TsModule"]) -> Flow:
    t = _Tracer(modules)
    for v in values:
        t.see(v, mod, func)
    return t.out


def passed(func: Node, call: Node, into: Flow) -> list[Node]:
    given = arguments(func, call)
    found = [v for k, v in given.items() if k in into.params]
    return found or [a for a in call_args(call) if ts.unwrap(a).type in NAMES and any(
        key is not None for name, (_, key) in ts.param_slots(func).items() if name in into.params)]


# --- who calls it --------------------------------------------------------------------------

@dataclass
class _Index:
    calls: dict[str, list[tuple[Node, Node | None]]] = field(default_factory=dict)
    values: set[str] = field(default_factory=set)  # names used without calling them
    classes: dict[str, Node] = field(default_factory=dict)


def _index(mod: "ts.TsModule") -> _Index:
    if mod.index is None:
        mod.index = index = _Index()
        called: set[int] = set()
        for n in ts.nodes(mod.root):
            if n.type == "call_expression":
                fn = kid(n, "function")
                last = kid(fn, "property") if fn is not None and \
                    fn.type == "member_expression" else fn
                if last is not None:
                    called.add(last.id)
                    index.calls.setdefault(ts.txt(last), []).append((n, ts.named_function(n)))
            elif n.type in CLASSES and kid(n, "name") is not None:
                index.classes.setdefault(ts.txt(kid(n, "name")), n)  # type: ignore[arg-type]
            elif (n.type in (*NAMES, "property_identifier") and n.id not in called
                  and n.parent is not None and n.parent.type in (
                      "arguments", "pair", "object", "array", "variable_declarator",
                      "jsx_expression", "member_expression", "assignment_expression")
                  and kid(n.parent, "name") != n and kid(n.parent, "key") != n):
                index.values.add(ts.txt(n))
    return mod.index


def handed_around(func: Node, modules: dict[str, "ts.TsModule"]) -> bool:
    name = ts.fname(func)
    return any(name in _index(m).values for m in modules.values() if m.kind == "production")


def _origin(name: str, mod: "ts.TsModule", modules: dict[str, "ts.TsModule"], depth: int = 0
            ) -> tuple["ts.TsModule", str] | None:
    """Where an imported name is really defined, through index files that re-export it."""
    imp = mod.imports.get(name)
    other = ts.resolve_module(mod, imp[0], modules) if imp is not None else None
    return _within(imp[1], other, modules, depth) if imp is not None and other is not None \
        else None


def _within(name: str, mod: "ts.TsModule", modules: dict[str, "ts.TsModule"], depth: int = 0
            ) -> tuple["ts.TsModule", str]:
    if depth < 6 and name not in mod.functions and name not in mod.consts \
            and name not in _index(mod).classes:
        for local, spec in mod.reexports:
            other = ts.resolve_module(mod, spec, modules)
            if other is None or (local is not None and local[0] != name):
                continue
            got = _within(local[1] if local is not None else name, other, modules, depth + 1)
            if local is not None or got[1] in got[0].exported:
                return got
    return mod, name


def resolve_function(fn: Node, mod: "ts.TsModule", modules: dict[str, "ts.TsModule"]
                     ) -> tuple["ts.TsModule", Node] | None:
    name = ts.dotted(ts.unwrap(fn))
    if name is None or name.count(".") > 1:
        return None
    head, _, last = name.rpartition(".")
    if head in ("", "this") and last in mod.functions:
        return mod, mod.functions[last]
    if head:
        imp = mod.imports.get(head)
        other = ts.resolve_module(mod, imp[0], modules) if imp and imp[1] == "*" else None
        hit = _within(last, other, modules) if other is not None else None
    else:
        hit = _origin(last, mod, modules)
    return (hit[0], hit[0].functions[hit[1]]) if hit and hit[1] in hit[0].functions else None


def _owner(func: Node | None) -> str | None:
    """The class a function is a method of."""
    p = func.parent if func is not None else None
    while p is not None and p.type not in CLASSES:
        if p.type in ts.FUNC_TYPES and ts.fname(p):
            return None
        p = p.parent
    name = kid(p, "name")
    return ts.txt(name) if name is not None else None


def _class(name: str | None, mod: "ts.TsModule", modules: dict[str, "ts.TsModule"]
           ) -> Class | None:
    if not name:
        return None
    if name in _index(mod).classes:
        return mod, name
    hit = _origin(name, mod, modules)
    return hit if hit is not None and hit[1] in _index(hit[0]).classes else None


def _hint(n: Node | None, mod: "ts.TsModule", modules: dict[str, "ts.TsModule"]) -> Class | None:
    """The class or interface in a type annotation: LLM, LLM | null, Promise<LLM>."""
    return next((c for x in ts.nodes(n) if x.type == "type_identifier"
                 and (c := _class(ts.txt(x), mod, modules))), None) if n is not None else None


def _instance(n: Node | None, mod: "ts.TsModule", func: Node | None,
              modules: dict[str, "ts.TsModule"], depth: int = 0) -> Class | None:
    """The class of the object an expression gives, when this repo shows it."""
    if n is None or depth > 6:
        return None
    n = ts.unwrap(n)
    again = depth + 1
    if n.type == "new_expression":
        ctor = kid(n, "constructor")
        return _class(ts.dotted(ctor), mod, modules) if ctor is not None else None
    if n.type == "this":
        own = _owner(func)
        return (mod, own) if own else None
    if n.type == "call_expression":
        fn = kid(n, "function")
        hit = resolve_function(fn, mod, modules) if fn is not None else None
        if hit is None:
            return None
        return _hint(kid(hit[1], "return_type"), hit[0], modules) or next(
            (c for r in _returns(hit[1]) if (c := _instance(r, *hit, modules, again))), None)
    if n.type == "identifier":
        name = ts.txt(n)
        if func is not None:
            for p in (kid(func, "parameters") or func).named_children:
                if kid(p, "pattern") is not None and ts.txt(
                        kid(p, "pattern")) == name:  # type: ignore[arg-type]
                    return _hint(kid(p, "type"), mod, modules)
            for k, v in _puts(func):
                if k == name and (made := _instance(v, mod, func, modules, again)):
                    return made
        const = ts.resolve_const(name, mod, modules)
        if const is None and (hit := _origin(name, mod, modules)) and hit[1] in hit[0].consts:
            const = hit[0], hit[0].consts[hit[1]]
        if const is not None:
            return _hint(kid(const[1], "type"), const[0], modules) or _instance(
                kid(const[1], "value"), const[0], None, modules, again)
        return None
    if n.type == "member_expression":
        held = _instance(kid(n, "object"), mod, func, modules, again)
        prop = kid(n, "property")
        return _field(ts.txt(prop), *held, modules, again) if held and prop is not None else None
    return None


def _field(name: str, mod: "ts.TsModule", owner: str, modules: dict[str, "ts.TsModule"],
           depth: int) -> Class | None:
    for n in ts.nodes(_index(mod).classes[owner]):
        value = None
        if n.type in ("public_field_definition", "property_signature"):
            target = kid(n, "name")
            hint, value = kid(n, "type"), kid(n, "value")
        elif n.type in ("required_parameter", "optional_parameter") and any(
                c.type == "accessibility_modifier" or c.type == "readonly" for c in n.children):
            target, hint = kid(n, "pattern"), kid(n, "type")  # constructor(private llm: LLM)
        elif n.type == "assignment_expression" and ts.dotted(
                kid(n, "left")) == f"this.{name}":  # type: ignore[arg-type]
            made = _instance(kid(n, "right"), mod, ts.named_function(n), modules, depth)
            if made is not None:
                return made
            continue
        else:
            continue
        if target is not None and ts.txt(target).lstrip("#") == name.lstrip("#"):
            made = _hint(hint, mod, modules) or _instance(value, mod, None, modules, depth)
            if made is not None:
                return made
    return None


def _parents(cls: Class, modules: dict[str, "ts.TsModule"]) -> list[Class]:
    """What a class extends or implements."""
    mod, name = cls
    heads = [c for c in _index(mod).classes[name].children
             if c.type in ("class_heritage", "extends_type_clause")]
    return [c for h in heads for x in ts.nodes(h) if x.type in ("identifier", "type_identifier")
            and (c := _class(ts.txt(x), mod, modules))]


def _runs(got: Class, want: Class, method: str, modules: dict[str, "ts.TsModule"]) -> bool:
    """Whether calling `method` on `got` can run the one in `want`."""
    def under(low: Class, high: Class, depth: int = 0) -> bool:
        return low == high or (depth < 6 and any(under(p, high, depth + 1)
                                                 for p in _parents(low, modules)))
    if got == want or under(want, got):
        return True
    body = _index(got[0]).classes[got[1]]
    return under(got, want) and not any(
        n.type == "method_definition" and ts.fname(n) == method for n in ts.nodes(body))


def calls_of(func: Node, mod: "ts.TsModule", modules: dict[str, "ts.TsModule"]
             ) -> tuple[list[Call], list[Call]]:
    """Production calls of `func`, and calls that may be of it: a method of the same name on an
    object whose class the code does not show."""
    name, cls = ts.fname(func), _owner(func)
    sure: list[Call] = []
    maybe: list[Call] = []
    for m in modules.values() if name else ():
        if m.kind != "production":
            continue
        for n, owner in _index(m).calls.get(name, ()):  # type: ignore[arg-type]
            if m is mod and func.start_byte <= n.start_byte < func.end_byte:
                continue
            fn = kid(n, "function")
            called = ts.dotted(fn) if fn is not None else None
            if cls is None or called == f"this.{name}" and m is mod and _owner(owner) == cls:
                hit = resolve_function(fn, m, modules) if fn is not None else None
                if hit is not None and hit[0] is mod and (
                        hit[1].start_byte == func.start_byte or cls is not None):
                    sure.append((n, m, owner))
            elif fn is not None and fn.type == "member_expression":
                got = _instance(kid(fn, "object"), m, owner, modules)
                if got is None:
                    maybe.append((n, m, owner))
                elif _runs(got, (mod, cls), name, modules):  # type: ignore[arg-type]
                    sure.append((n, m, owner))
    return _without_backups(sure), maybe


def _without_backups(calls: list[Call]) -> list[Call]:
    """A call in a `catch` stands in for the one in its `try`: it is the same job."""
    def backup(call: Node, mod: "ts.TsModule") -> bool:
        p, below = call.parent, call
        while p is not None:
            if p.type == "try_statement" and below == kid(p, "handler"):
                body = kid(p, "body")
                return body is not None and any(
                    m is mod and body.start_byte <= c.start_byte < body.end_byte
                    for c, m, _ in calls)
            p, below = p.parent, p
        return False
    return [c for c in calls if not backup(c[0], c[1])]


def above(func: Node, mod: "ts.TsModule", into: Flow, modules: dict[str, "ts.TsModule"],
          depth: int = 0) -> list[Above]:
    """What each caller of a function that passes a prompt along adds to it. See shared.above."""
    out = []
    for call, where, owner in calls_of(func, mod, modules)[0]:
        got = flow(passed(func, call, into), where, owner, modules)
        up = [] if owner is None or owner == func or depth > 4 or got.own or not got.params \
            else above(owner, where, got, modules, depth + 1)
        loose = (not up and bool(got.params) and not got.own and owner is not None
                 and not calls_of(owner, where, modules)[0] and handed_around(owner, modules))
        out.append(Above(
            words=max([got.words, *(u.words for u in up)]),
            unknown=got.unknown or any(u.unknown for u in up),
            built=got.built or any(u.built for u in up),
            loose=loose or any(u.loose for u in up)))
    return out
