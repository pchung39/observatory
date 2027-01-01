"""Which functions only pass a prompt along, and who calls them (Python).

Many apps send every model call through one shared function. That function is not a job: the
functions that write the instructions are. `flow` reads what a function adds to the prompt
itself, and `callers` finds the calls of it, also through a class or a package's __init__.
"""

import ast
import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from observatory.discovery.python import (
    PROMPT_ARGS,
    Module,
    Modules,
    dotted,
    enclosing,
    keywords,
    module_const,
    resolve_const,
    resolve_function,
)

Func = ast.FunctionDef | ast.AsyncFunctionDef
Class = tuple[Module, str]
Call = tuple[ast.Call, Module, Func | None]  # a call, its file and the function it is in
OWN_WORDS = 4  # this much fixed text reads as instructions, not as a label such as "Title:"
FILLS = {"format", "render", "substitute", "safe_substitute", "format_map"}
REST = "**"  # stands for a function's **kwargs


@dataclass
class Flow:
    """Where a prompt comes from, seen from one function."""
    params: set[str] = field(default_factory=set)  # parameters whose value reaches the prompt
    words: int = 0  # fixed words the function adds
    unknown: bool = False  # a part that may hold instructions, but cannot be read
    built: bool = False  # it writes the messages themselves: {"role": …, "content": …}

    @property
    def own(self) -> bool:
        return self.words >= OWN_WORDS or self.unknown


@dataclass
class Above:
    """What one caller adds to the prompt, or else what the callers above it do."""
    words: int = 0
    unknown: bool = False  # a part of it cannot be read, such as a prompt from another package
    built: bool = False  # it writes the messages themselves
    loose: bool = False  # it only passes the prompt along, and who uses it was not found


def is_shared(into: Flow, callers: list[Above]) -> bool:
    """Whether a function only passes a prompt along, so that the jobs are its callers.

    Going up only makes sense when someone there writes part of the prompt. A function whose
    callers only hand it data, such as extract_order(email), is the job itself. With its own
    instructions, such as "You are a helpful assistant.", it is shared only when at least two
    callers write their own too.
    """
    if not into.params:
        return False
    instructing = sum(c.words >= OWN_WORDS for c in callers)
    if into.own:
        return instructing >= 2
    return instructing >= 1 or any(c.built or c.unknown for c in callers) or sum(
        c.words > 0 for c in callers) >= 2


def keeps_text(name: str) -> bool:
    """Whether the words given to a call stay in the prompt: Message("…"), dedent("…"). Words
    given to any other call, such as a database query, are not instructions."""
    return name[:1].isupper() or re.search(
        r"prompt|template|message|dedent|join|concat|format|text|content|str", name, re.I
    ) is not None


def words(text: str) -> int:
    return len(re.findall(r"[^\W\d_]{2,}", text))


def param_names(func: Func | None) -> set[str]:
    if func is None:
        return set()
    a = func.args
    return {p.arg for p in [*a.posonlyargs, *a.args, *a.kwonlyargs]} - {"self", "cls"}


# --- what reaches the prompt ---------------------------------------------------------------

def _given(name: str, func: Func) -> list[ast.expr]:
    """Everything this function puts in a local name: assignments, additions and loops."""
    given: dict[str, list[ast.expr]] | None = getattr(func, "given", None)
    if given is None:
        given = {}
        for n in ast.walk(func):
            for target, value in _puts(n):
                for x in target.elts if isinstance(target, (ast.Tuple, ast.List)) else [target]:
                    if isinstance(x, ast.Name):
                        given.setdefault(x.id, []).append(value)
        func.given = given  # type: ignore[union-attr]
    return given.get(name, [])


def _puts(n: ast.AST) -> Iterator[tuple[ast.expr, ast.expr]]:
    """(name, value) for each name a node fills or adds to."""
    if isinstance(n, ast.Assign):
        yield from ((t, n.value) for t in n.targets)
    elif isinstance(n, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)) and n.value is not None:
        yield n.target, n.value
    elif isinstance(n, (ast.For, ast.AsyncFor, ast.comprehension)):
        yield n.target, n.iter
    elif (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.args
          and n.func.attr in ("append", "extend", "insert")):
        yield n.func.value, n.args[-1]


class _Tracer:
    def __init__(self, modules: Modules) -> None:
        self.modules = modules
        self.out = Flow()
        self.seen: set[tuple[int, str]] = set()

    def see(self, node: ast.expr | None, mod: Module, func: Func | None, depth: int = 0) -> None:
        if node is None or depth > 25:
            return
        again = [x for x in ast.iter_child_nodes(node) if isinstance(x, ast.expr)]
        if isinstance(node, ast.Constant):
            self.out.words += words(node.value) if isinstance(node.value, str) else 0
            return
        if isinstance(node, ast.Name):
            self.name(node.id, mod, func, depth)
            return
        if isinstance(node, ast.Dict):
            fields = {k.value: v for k, v in zip(node.keys, node.values, strict=True)
                      if isinstance(k, ast.Constant)}
            text = [fields[k] for k in ("content", "text", "parts") if k in fields]
            self.out.built |= "role" in fields
            again = text if "role" in fields or "type" in fields else text or list(node.values)
        elif isinstance(node, ast.Attribute):
            self.attribute(node, mod, func, depth)
            return
        elif isinstance(node, ast.Call):
            self.call(node, mod, func, depth)
            return
        elif isinstance(node, ast.IfExp):
            again = [node.body, node.orelse]
        elif isinstance(node, ast.Subscript):
            again = [node.value]
        elif isinstance(node, (ast.ListComp, ast.GeneratorExp, ast.SetComp)):
            again = [node.elt]  # its names lead back to what it loops over
        elif isinstance(node, (ast.Compare, ast.Lambda)):
            return
        for x in again:
            self.see(x, mod, func, depth + 1)

    def name(self, name: str, mod: Module, func: Func | None, depth: int) -> None:
        key = (id(func) if func is not None else id(mod), name)
        if key in self.seen or name in ("self", "cls"):
            return
        self.seen.add(key)
        given = list(_given(name, func)) if func is not None else []
        if name in param_names(func):
            self.out.params.add(name)
        elif func is not None and func.args.kwarg and func.args.kwarg.arg == name:
            self.out.params.add(REST)
        elif not given:
            const = resolve_const(name, mod, self.modules)
            if const is not None:
                self.see(const[1].value, const[0], None, depth + 1)
            elif name in mod.imports:
                self.out.unknown = True
        for value in given:
            self.see(value, mod, func, depth + 1)

    def attribute(self, node: ast.Attribute, mod: Module, func: Func | None, depth: int) -> None:
        const = module_const(node, mod, self.modules)
        if const is not None:
            self.see(const[1].value, const[0], None, depth + 1)
            return
        root: ast.expr = node
        while isinstance(root, (ast.Attribute, ast.Subscript)):
            root = root.value
        if isinstance(root, ast.Name) and (root.id in ("self", "cls") or (
                root.id in mod.imports and root.id not in param_names(func))):
            self.out.unknown = True  # a setting of the object, or a file we do not have
            return
        self.see(root, mod, func, depth + 1)

    def call(self, node: ast.Call, mod: Module, func: Func | None, depth: int) -> None:
        values = [*node.args, *(k.value for k in node.keywords if k.arg not in ("role", "type"))]
        self.out.built |= {"role", "content"} <= {k.arg for k in node.keywords}  # Message(…)
        hit = resolve_function(node.func, mod, self.modules)
        if hit is not None and depth < 8:
            helper_mod, helper = hit
            inner = _Tracer(self.modules)
            inner.seen = self.seen
            for n in ast.walk(helper):
                if isinstance(n, ast.Return):
                    inner.see(n.value, helper_mod, helper, depth + 1)
            self.out.words += inner.out.words
            self.out.unknown |= inner.out.unknown
            self.out.built |= inner.out.built
            passed = arguments(helper, node)
            for p in inner.out.params or set(passed):
                self.see(passed.get(p), mod, func, depth + 1)
            return
        if isinstance(node.func, ast.Attribute):
            # A method keeps what it is called on: text.format(...), messages.copy().
            on = node.func.value
            name = dotted(on) or ""
            imported = name.split(".")[0] in mod.imports
            known = not imported or node.func.attr in FILLS or resolve_const(
                name, mod, self.modules) is not None or (isinstance(on, ast.Attribute)
                and module_const(on, mod, self.modules) is not None)
            if known:  # not json.dumps(x), where json holds no text
                self.see(on, mod, func, depth + 1)
            values = [v for v in values if not isinstance(v, ast.Constant) or not known]
        if not [v for v in values if not isinstance(v, ast.Constant)] and hit is None \
                and isinstance(node.func, ast.Name) and node.func.id in mod.imports:
            self.out.unknown = True  # load_prompt("triage")
        before = self.out.words
        for v in values:
            self.see(v.value if isinstance(v, ast.Starred) else v, mod, func, depth + 1)
        last = node.func.attr if isinstance(node.func, ast.Attribute) else dotted(node.func) or ""
        if not keeps_text(last):
            self.out.words = before


def arguments(func: Func, call: ast.Call) -> dict[str, ast.expr]:
    """What a call passes for each parameter. Names it does not declare go to its **kwargs."""
    declared = [p.arg for p in [*func.args.posonlyargs, *func.args.args]]
    if declared and declared[0] in ("self", "cls"):
        declared = declared[1:]
    out = dict(zip(declared, call.args, strict=False))
    return out | {kw.arg: kw.value for kw in call.keywords if kw.arg}


def flow(values: list[ast.expr], mod: Module, func: Func | None,
         modules: Modules) -> Flow:
    t = _Tracer(modules)
    for v in values:
        t.see(v, mod, func)
    return t.out


def prompts(call: ast.Call, func: Func | None) -> list[ast.expr]:
    """The prompt arguments of a model call, also the ones inside `**kwargs`."""
    return [kw.value for kw in keywords(call, func) if kw.arg in PROMPT_ARGS] + [
        kw.value for kw in call.keywords if kw.arg is None and func is not None
        and func.args.kwarg is not None and isinstance(kw.value, ast.Name)
        and kw.value.id == func.args.kwarg.arg]


# --- who calls it --------------------------------------------------------------------------

@dataclass
class _Index:
    calls: dict[str, list[tuple[ast.Call, Func | None]]]  # by the last part of the name
    values: set[str]  # names used without calling them
    classes: dict[str, ast.ClassDef]
    owner: dict[int, str]  # id(function) -> the class it is a method of
    objects: list[tuple[ast.Call, Func | None, Class]] | None = None  # calls of an object itself


def _index(mod: Module) -> _Index:
    if mod.index is None:
        owners = enclosing(mod)
        calls: dict[str, list] = {}
        classes: dict[str, ast.ClassDef] = {}
        owner: dict[int, str] = {}
        for n in ast.walk(mod.tree):
            if isinstance(n, ast.Call):
                last = n.func.attr if isinstance(n.func, ast.Attribute) else dotted(n.func)
                if last:
                    calls.setdefault(last, []).append((n, owners.get(id(n))))
            elif isinstance(n, ast.ClassDef):
                classes.setdefault(n.name, n)
                owner |= {id(x): n.name for x in n.body
                          if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef))}
        called = {id(n.func) for group in calls.values() for n, _ in group}
        values = {n.attr if isinstance(n, ast.Attribute) else n.id for n in ast.walk(mod.tree)
                  if isinstance(n, (ast.Name, ast.Attribute)) and id(n) not in called
                  and isinstance(n.ctx, ast.Load)}
        mod.index = _Index(calls, values, classes, owner)
    return mod.index


def _origin(target: str, modules: Modules, depth: int = 0) -> str:
    """Where an imported name is really defined, through packages that re-export it."""
    source, _, name = target.rpartition(".")
    mod = modules.get(source)
    if mod is None:
        return target
    if depth > 5 or name in mod.functions or name in _index(mod).classes \
            or name not in mod.imports:
        return f"{mod.name}.{name}"
    return _origin(mod.imports[name][0], modules, depth + 1)


def handed_around(func: Func, modules: Modules) -> bool:
    """Whether the code uses this function as a value: `LightRAG(llm=openai_complete)`."""
    return any(func.name in _index(m).values for m in modules.values() if m.kind == "production")


def _class(node: ast.expr | None, mod: Module, modules: Modules) -> Class | None:
    """The class of this repo that a name or a type hint stands for."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        node = ast.Name(node.value)  # a hint written as text
    if isinstance(node, ast.BinOp):  # LLM | None
        return _class(node.left, mod, modules) or _class(node.right, mod, modules)
    if isinstance(node, ast.Subscript):  # Optional[LLM]
        return _class(node.slice, mod, modules)
    name = dotted(node) if node is not None else None
    if not name:
        return None
    if name in _index(mod).classes:
        return mod, name
    head, _, rest = name.partition(".")
    target = mod.imports.get(head, ("", 0))[0]
    source, _, last = _origin(f"{target}.{rest}" if rest else target, modules).rpartition(".")
    other = modules.get(source)
    return (other, last) if other is not None and last in _index(other).classes else None


def _instance(node: ast.expr | None, mod: Module, func: Func | None, modules: Modules,
              depth: int = 0) -> Class | None:
    """The class of the object an expression gives, when this repo shows it."""
    if node is None or depth > 6:
        return None
    again = depth + 1
    if isinstance(node, ast.Await):
        return _instance(node.value, mod, func, modules, again)
    if isinstance(node, ast.BoolOp):
        return next((c for v in node.values if (c := _instance(v, mod, func, modules, again))),
                    None)
    if isinstance(node, ast.Call):
        made = _class(node.func, mod, modules)
        if made is not None:
            return made
        hit = resolve_function(node.func, mod, modules)
        if hit is None:
            return None
        where, factory = hit
        return _class(factory.returns, where, modules) or next(
            (c for n in ast.walk(factory) if isinstance(n, ast.Return)
             and (c := _instance(n.value, where, factory, modules, again))), None)
    own = _index(mod).owner.get(id(func)) if func is not None else None
    if isinstance(node, ast.Name):
        if node.id in ("self", "cls"):
            return (mod, own) if own else None
        if func is not None:
            for p in [*func.args.posonlyargs, *func.args.args, *func.args.kwonlyargs]:
                if p.arg == node.id:
                    return _class(p.annotation, mod, modules)
            for value in _given(node.id, func):
                made = _instance(value, mod, func, modules, again)
                if made is not None:
                    return made
        const = resolve_const(node.id, mod, modules)
        return _instance(const[1].value, const[0], None, modules, again) if const else None
    if isinstance(node, ast.Attribute):
        if dotted(node.value) in ("self", "cls") and own:
            return _field(node.attr, mod, own, modules, again)
        const = module_const(node, mod, modules)
        if const is not None:
            return _instance(const[1].value, const[0], None, modules, again)
        held = _instance(node.value, mod, func, modules, again)  # clients.llm
        return _field(node.attr, *held, modules, again) if held is not None else None
    return None


def _field(name: str, mod: Module, owner: str, modules: Modules,
           depth: int) -> Class | None:
    """The class of `self.name`, from a type hint or from where the object sets it."""
    body = _index(mod).classes[owner].body
    for item in body:
        if (isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name)
                and item.target.id == name):
            return _class(item.annotation, mod, modules)
    for method in body:
        if not isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for n in ast.walk(method):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target] if isinstance(
                n, ast.AnnAssign) else []
            if any(dotted(t) == f"self.{name}" for t in targets):
                made = _instance(n.value, mod, method, modules, depth)  # type: ignore[union-attr]
                if made is not None:
                    return made
    return None


def _inherits(got: Class, want: Class, method: str, modules: Modules,
              depth: int = 0) -> bool:
    """Whether calling `method` on `got` runs the one written in `want`."""
    mod, name = got
    if mod is want[0] and name == want[1]:
        return True
    cls = _index(mod).classes[name]
    if depth > 6 or any(getattr(x, "name", None) == method for x in cls.body):
        return False
    bases = [b for x in cls.bases if (b := _class(x, mod, modules)) is not None]
    return any(_inherits(b, want, method, modules, depth + 1) for b in bases)


def _runs(got: Class, want: Class, method: str, modules: Modules) -> bool:
    """Whether calling `method` on `got` can run the one in `want`: it inherits it, or it is a
    base class that `want` stands in for."""
    return _inherits(got, want, method, modules) or _extends(want, got, modules)


def _extends(cls: Class, base: Class, modules: Modules, depth: int = 0) -> bool:
    mod, name = cls
    parents = [b for x in _index(mod).classes[name].bases if (b := _class(x, mod, modules))]
    return depth < 6 and any((b[0] is base[0] and b[1] == base[1])
                             or _extends(b, base, modules, depth + 1) for b in parents)


def _object_calls(mod: Module, modules: Modules
                  ) -> list[tuple[ast.Call, Func | None, Class]]:
    """Calls of an object itself, such as self.llm(prompt), with the object's class."""
    index = _index(mod)
    if index.objects is None:
        index.objects = [
            (n, owner, got) for group in index.calls.values() for n, owner in group
            if isinstance(n.func, (ast.Name, ast.Attribute))
            and resolve_function(n.func, mod, modules) is None
            and (got := _instance(n.func, mod, owner, modules)) is not None]
    return index.objects


def calls_of(func: Func, mod: Module, modules: Modules
             ) -> tuple[list[Call], list[Call]]:
    """Production calls of `func` in this repo, and calls that may be of it: a method of the
    same name on an object whose class the code does not show."""
    if id(func) in modules.callers:
        return modules.callers[id(func)]
    sure: list[Call] = []
    maybe: list[Call] = []
    cls = _index(mod).owner.get(id(func))
    for m in modules.values():
        if m.kind != "production":
            continue
        if func.name == "__call__" and cls is not None:  # self.llm(prompt)
            sure += [(node, m, owner) for node, owner, got in _object_calls(m, modules)
                     if owner is not func and _runs(got, (mod, cls), func.name, modules)]
            continue
        for node, owner in _index(m).calls.get(func.name, ()):
            if owner is func:
                continue
            name = dotted(node.func) or ""
            head = name.split(".")[0]
            target = m.imports.get(head, ("", 0))[0]
            own = m is mod and (name == func.name or head in ("self", "cls")
                                and name.count(".") == 1)
            if own or _origin(target, modules) == f"{mod.name}.{func.name}" or (
                    modules.get(target) is mod and name.count(".") == 1):
                sure.append((node, m, owner))
            elif cls is not None and isinstance(node.func, ast.Attribute):
                got = _instance(node.func.value, m, owner, modules)
                if got is None:
                    maybe.append((node, m, owner))
                elif _runs(got, (mod, cls), func.name, modules):
                    sure.append((node, m, owner))
    modules.callers[id(func)] = _without_backups(sure), maybe
    return modules.callers[id(func)]


def _without_backups(calls: list[Call]) -> list[Call]:
    """A call in an `except` stands in for the one in its `try`: it is the same job."""
    ids = {id(c) for c, _, _ in calls}
    drop: set[int] = set()
    for scope in {id(o): o for _, _, o in calls if o is not None}.values():
        for t in ast.walk(scope):
            if isinstance(t, ast.Try):
                tried = {id(n) for s in t.body for n in ast.walk(s)} & ids
                if tried:
                    drop |= {id(n) for h in t.handlers for n in ast.walk(h)} & ids
    return [c for c in calls if id(c[0]) not in drop]


def above(func: Func, into: Flow, modules: Modules, depth: int = 0) -> list[Above]:
    """What each caller of a function that passes a prompt along adds to it."""
    sure, maybe = calls_of(func, modules.home(func), modules)
    out = []
    for call, mod, owner in sure:
        got = flow(passed(func, call, into), mod, owner, modules)
        up = [] if owner is None or owner is func or depth > 4 or got.own or not got.params \
            else above(owner, got, modules, depth + 1)
        loose = (not up and bool(got.params) and not got.own and owner is not None
                 and not calls_of(owner, mod, modules)[0]
                 and (owner.name == "__call__" or handed_around(owner, modules)))
        out.append(Above(
            words=max([got.words, *(u.words for u in up)]),
            unknown=got.unknown or any(u.unknown for u in up),
            built=got.built or any(u.built for u in up),
            loose=loose or any(u.loose for u in up)))
    return out


def passed(func: Func, call: ast.Call, into: Flow) -> list[ast.expr]:
    """What a caller gives for the parameters that reach the prompt."""
    given = arguments(func, call)
    declared = param_names(func)
    return [v for k, v in given.items()
            if k in into.params or (REST in into.params and k not in declared
                                    and k in PROMPT_ARGS)]
