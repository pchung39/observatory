"""Find model calls in Python source and the facts around them, by reading the syntax tree.

Nothing is imported or run. A call is recognised by its method chain (for example
`client.chat.completions.create`) and traced to a client built from a known SDK. Facts are
resolved through the code that is visible: constants, environment reads (by variable name
only), local assignments, function parameters and, for wrappers, the arguments their
callers pass. Whatever cannot be read statically is reported as unknown, never guessed.
"""

import ast
import re
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from observatory.discovery.inventory import CallSite, Fact, Kind, Possible

SDKS = {
    "openai": "OpenAI", "anthropic": "Anthropic", "google.genai": "Google Gemini",
    "google.generativeai": "Google Gemini", "litellm": "LiteLLM", "mistralai": "Mistral",
    "cohere": "Cohere", "groq": "Groq", "together": "Together", "ollama": "Ollama",
}
KNOWN = {*sys.stdlib_module_names, *(name.split(".")[0] for name in SDKS)}  # never the repo's own
CLIENTS = {
    "OpenAI": "OpenAI", "AsyncOpenAI": "OpenAI", "AzureOpenAI": "Azure OpenAI",
    "AsyncAzureOpenAI": "Azure OpenAI", "Anthropic": "Anthropic", "AsyncAnthropic": "Anthropic",
    "AnthropicBedrock": "Anthropic on Bedrock", "AnthropicVertex": "Anthropic on Vertex",
    "Mistral": "Mistral", "Groq": "Groq", "AsyncGroq": "Groq", "Together": "Together",
    "Cohere": "Cohere", "ClientV2": "Cohere",
}
# Method chains that call a model, longest first. "Distinctive" chains are reported even when
# the client cannot be traced; ambiguous ones (Twilio also has messages.create) only when the
# repo imports a matching SDK.
METHODS: list[tuple[tuple[str, ...], bool]] = [
    (("beta", "chat", "completions", "parse"), True),
    (("chat", "completions", "create"), True),
    (("chat", "completions", "parse"), True),
    (("ChatCompletion", "create"), True),
    (("responses", "create"), True),
    (("responses", "parse"), True),
    (("models", "generate_content"), True),
    (("messages", "create"), False),
    (("messages", "stream"), False),
    (("chat", "complete"), False),
    (("completions", "create"), False),
]
FUNCTIONS = {"litellm.completion", "litellm.acompletion", "ollama.chat", "ollama.generate"}
PROMPT_ARGS = ("system", "messages", "input", "instructions", "prompt", "contents")
FORMAT_ARGS = ("response_format", "text_format", "response_model", "tools", "tool_choice",
               "response_mime_type", "response_schema")
VALIDATORS = {"model_validate", "model_validate_json", "parse_obj", "parse_raw",
              "validate_python", "validate_json", "validate"}
SIDE_EFFECTS = {"write", "write_text", "write_bytes", "save", "commit", "execute",
                "executemany", "insert", "insert_one", "insert_many", "update", "update_one",
                "delete", "post", "put", "patch", "send", "publish"}
TEST_PARTS = {"tests", "test", "__tests__", "spec", "specs"}
EXAMPLE_PARTS = {"examples", "example", "samples", "sample", "demo", "demos"}


def cite(path: str, node: ast.AST) -> str:
    first = getattr(node, "lineno", 0)
    last = getattr(node, "end_lineno", first) or first
    return f"{path}:{first}" if last == first else f"{path}:{first}-{last}"


def unparse(node: ast.AST, limit: int = 80) -> str:
    text = re.sub(r"\s+", " ", ast.unparse(node))
    return text if len(text) <= limit else text[: limit - 1] + "…"


def dotted(node: ast.AST) -> str | None:
    """`a.b.c` for a chain of names and attributes, else None."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def kind_of(path: str, tree: ast.Module) -> Kind:
    parts = Path(path).parts
    name = Path(path).name
    if (TEST_PARTS & set(parts[:-1]) or name.startswith("test_") or name.endswith("_test.py")
            or name == "conftest.py"):
        return "test"
    if EXAMPLE_PARTS & set(parts[:-1]):
        return "example"
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in ("unittest.mock", "mock"):
            return "mock"
        if isinstance(node, ast.Import) and any(a.name in ("unittest.mock", "mock")
                                                for a in node.names):
            return "mock"
    return "production"


@dataclass
class Module:
    path: str
    name: str  # dotted module name, from the path
    tree: ast.Module
    source: str
    kind: Kind
    imports: dict[str, tuple[str, int]] = field(default_factory=dict)  # local -> (target, line)
    consts: dict[str, ast.Assign] = field(default_factory=dict)  # module-level assignments
    clients: dict[str, tuple[str, ast.Call]] = field(default_factory=dict)  # name -> provider
    functions: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = field(default_factory=dict)
    index: Any = None  # its calls and classes by name, filled when first needed

    def sdk_imports(self) -> dict[str, tuple[str, int]]:
        """Provider -> (imported module, line) for SDKs this file imports."""
        out: dict[str, tuple[str, int]] = {}
        for target, line in self.imports.values():
            for mod, provider in SDKS.items():
                if target == mod or target.startswith(mod + "."):
                    out.setdefault(provider, (target, line))
        return out


class Modules(dict[str, Module]):
    """Modules by name. Code under a folder such as src/ is imported without that folder's
    name, so a name that is not found is also looked for in the folders code is kept in."""
    def __init__(self, mods: Iterable[Module]) -> None:
        super().__init__({m.name: m for m in mods})
        self.roots: list[str] = []
        self.callers: dict[int, Any] = {}  # id(function) -> who calls it, once looked up
        self._homes: dict[int, Module] = {}
        folders: dict[str, set[str]] = {}  # imported name -> the folders that hold it
        for name in self:
            parts = name.split(".")
            for i in range(1, len(parts)):
                folders.setdefault(".".join(parts[i:]), set()).add(".".join(parts[:i]))
        for m in self.values():
            for target, _ in m.imports.values():
                if target.split(".")[0] in KNOWN:
                    continue
                for name in (target, target.rpartition(".")[0]):
                    held = folders.get(name, set())
                    if name and name not in self and len(held) == 1:
                        self.roots += held - set(self.roots)

    def home(self, func: ast.FunctionDef | ast.AsyncFunctionDef) -> Module:
        """The file a function is written in."""
        if not self._homes:
            self._homes = {id(n): m for m in self.values() for n in ast.walk(m.tree)
                           if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        return self._homes[id(func)]

    def get(self, name: str, default=None):  # type: ignore[no-untyped-def, override]
        if name in self or not name:
            return super().get(name, default)
        return next((self[f"{r}.{name}"] for r in self.roots if f"{r}.{name}" in self), default)


def module_name(path: str) -> str:
    parts = list(Path(path).with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def import_source(mod: Module, node: ast.ImportFrom) -> str:
    """The module a `from … import` reads, with leading dots resolved against this file."""
    if not node.level:
        return node.module or ""
    package = mod.name.split(".")
    drop = node.level - Path(mod.path).name.startswith("__init__.")
    base = package[: len(package) - drop] if drop else package
    return ".".join([*base, *([node.module] if node.module else [])])


def load(root: Path, rel: str) -> Module:
    source = (root / rel).read_text(encoding="utf-8", errors="replace")
    tree = ast.parse(source, filename=rel)
    mod = Module(rel, module_name(rel), tree, source, kind_of(rel, tree))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                mod.imports[a.asname or a.name.split(".")[0]] = (
                    a.name if a.asname else a.name.split(".")[0], node.lineno)
        elif isinstance(node, ast.ImportFrom):
            source = import_source(mod, node)
            for a in node.names if source else ():
                mod.imports[a.asname or a.name] = (f"{source}.{a.name}", node.lineno)
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    mod.consts[t.id] = node
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            mod.functions[node.name] = node
        elif isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    mod.functions.setdefault(item.name, item)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            provider = client_provider(mod, node.value)
            if provider:
                for t in node.targets:
                    name = dotted(t)
                    if name:
                        mod.clients[name] = (provider, client_call(mod, node.value))
    return mod


def client_provider(mod: Module, call: ast.Call) -> str | None:
    """The provider of a client constructor call such as OpenAI(...) or anthropic.Anthropic(),
    also when it is passed through a wrapper: wrap_openai(OpenAI()), instructor.from_openai(...)."""
    return sdk_constructor(mod, client_call(mod, call))


def client_call(mod: Module, call: ast.Call) -> ast.Call:
    """The SDK constructor itself, inside a wrapper if there is one: what to cite."""
    if sdk_constructor(mod, call) is not None:
        return call
    return next((a for a in call.args if isinstance(a, ast.Call)
                 and sdk_constructor(mod, a) is not None), call)


def sdk_constructor(mod: Module, call: ast.Call) -> str | None:
    name = dotted(call.func)
    if not name:
        return None
    head, _, last = name.rpartition(".")
    if last not in CLIENTS:
        return None
    target = mod.imports.get(head or last, ("", 0))[0]
    if any(target == m or target.startswith(m + ".") for m in SDKS):
        return CLIENTS[last]
    return None


# --- frames: a function, and what its parameters are bound to by a caller ------------------

@dataclass
class Frame:
    mod: Module
    func: ast.FunctionDef | ast.AsyncFunctionDef | None
    bindings: dict[str, tuple[ast.expr, "Frame"]] = field(default_factory=dict)
    caller: tuple[ast.Call, "Frame"] | None = None  # the call into this function, for wrappers
    upto: int = 10**9  # only assignments before this line count

    @property
    def params(self) -> list[ast.arg]:
        if self.func is None:
            return []
        a = self.func.args
        return [*a.posonlyargs, *a.args, *a.kwonlyargs]

    def default(self, name: str) -> ast.expr | None:
        if self.func is None:
            return None
        a = self.func.args
        positional = [*a.posonlyargs, *a.args]
        for arg, d in zip(positional[len(positional) - len(a.defaults):], a.defaults,
                          strict=True):
            if arg.arg == name:
                return d
        for arg, d in zip(a.kwonlyargs, a.kw_defaults, strict=True):
            if arg.arg == name:
                return d
        return None

    def local(self, name: str) -> ast.Assign | None:
        if self.func is None:
            return None
        found = None
        for node in ast.walk(self.func):
            if (isinstance(node, ast.Assign) and node.lineno < self.upto
                    and any(isinstance(t, ast.Name) and t.id == name for t in node.targets)):
                if found is None or node.lineno > found.lineno:
                    found = node
        return found


def bind(callee: ast.FunctionDef | ast.AsyncFunctionDef, call: ast.Call,
         caller: Frame) -> dict[str, tuple[ast.expr, Frame]]:
    params = [*callee.args.posonlyargs, *callee.args.args]
    if params and params[0].arg in ("self", "cls"):
        params = params[1:]
    out: dict[str, tuple[ast.expr, Frame]] = {}
    for p, a in zip(params, call.args, strict=False):
        out[p.arg] = (a, caller)
    for kw in call.keywords:
        if kw.arg:
            out[kw.arg] = (kw.value, caller)
    return out


ENV_GETS = {"os.environ.get", "os.getenv", "environ.get", "getenv"}


def env_read(node: ast.expr) -> tuple[str, str | None] | None:
    """(variable, fallback) for os.environ.get("X", "d"), os.getenv, os.environ["X"]."""
    if isinstance(node, ast.Call) and dotted(node.func) in ENV_GETS and node.args:
        var = node.args[0]
        if isinstance(var, ast.Constant) and isinstance(var.value, str):
            fallback = node.args[1] if len(node.args) > 1 else None
            text = (fallback.value if isinstance(fallback, ast.Constant)
                    and isinstance(fallback.value, str) else None)
            return var.value, text
    if (isinstance(node, ast.Subscript) and dotted(node.value) in ("os.environ", "environ")
            and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str)):
        return node.slice.value, None
    return None


def model_fact(node: ast.expr | None, frame: Frame, call_cite: str,
               modules: dict[str, Module], note: str | None = None) -> Fact:
    if node is None:
        return Fact(value="not set in the call", status="unknown", cite=[call_cite],
                    note="no model argument")
    here = cite(frame.mod.path, node)
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return Fact(value=node.value, status="observed", cite=[here], note=note)
    env = env_read(node)
    if env:
        var, fallback = env
        if fallback is not None:
            return Fact(value=fallback, status="unknown", cite=[here],
                        note=f"the environment variable {var} decides at runtime; "
                             f"'{fallback}' is only the fallback")
        return Fact(value="unknown", status="unknown", cite=[here],
                    note=f"set at runtime by the environment variable {var}")
    if isinstance(node, ast.Name):
        name = node.id
        if name in frame.bindings:
            expr, outer = frame.bindings[name]
            return model_fact(expr, outer, call_cite, modules, note)
        local = frame.local(name)  # a reassignment, even of a parameter, wins over its default
        if local is not None and not _mentions(local.value, name):
            return model_fact(local.value, frame, call_cite, modules, note)
        if local is not None and isinstance(local.value, ast.BoolOp):
            return model_fact(local.value, frame, call_cite, modules, note)
        if any(p.arg == name for p in frame.params):
            d = frame.default(name)
            if d is not None:
                return model_fact(d, frame, call_cite, modules,
                                  f"default of parameter `{name}`; a caller may pass another")
            return Fact(value="unknown", status="unknown", cite=[here],
                        note=f"passed in by the caller as `{name}`")
        const = resolve_const(name, frame.mod, modules)
        if const is not None:
            m, assign = const
            return model_fact(assign.value, Frame(m, None), call_cite, modules, note)
    if isinstance(node, ast.Attribute):
        const = module_const(node, frame.mod, modules)
        if const is not None:
            m, assign = const
            return model_fact(assign.value, Frame(m, None), call_cite, modules, note)
    if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
        return or_chain(node, frame, here, modules)
    return Fact(value=unparse(node), status="unknown", cite=[here], note="computed at runtime")


def _mentions(node: ast.expr, name: str) -> bool:
    return any(isinstance(n, ast.Name) and n.id == name for n in ast.walk(node))


def or_chain(node: ast.BoolOp, frame: Frame, here: str, modules: dict[str, Module]) -> Fact:
    """`a or os.environ.get("X") or DEFAULTS[key]`: the first value that is set wins. The
    defaults can be read; whatever comes before them can override them at runtime."""
    overrides: list[str] = []
    defaults: list[str] = []
    for v in node.values:
        env = env_read(v)
        if env:
            overrides.append(f"the environment variable {env[0]}")
            if env[1] is not None:
                defaults.append(env[1])
        elif isinstance(v, ast.Constant) and isinstance(v.value, str):
            defaults.append(v.value)
        elif isinstance(v, ast.Subscript) and isinstance(v.value, ast.Name):
            const = resolve_const(v.value.id, frame.mod, modules)
            values = const[1].value if const is not None else None
            if isinstance(values, ast.Dict):
                defaults += [x.value for x in values.values
                             if isinstance(x, ast.Constant) and isinstance(x.value, str)]
            else:
                overrides.append(f"`{unparse(v, 40)}`")
        elif isinstance(v, ast.Name) and any(p.arg == v.id for p in frame.params):
            overrides.append(f"the caller's `{v.id}`")
        else:
            overrides.append(f"`{unparse(v, 40)}`")
    if not defaults:
        return Fact(value=unparse(node), status="unknown", cite=[here], note="computed at runtime")
    return Fact(value=" or ".join(dict.fromkeys(defaults)), status="inferred", cite=[here],
                note=("by default; " + " or ".join(overrides) + " can choose another at runtime")
                if overrides else None)


def module_const(node: ast.Attribute, mod: Module,
                 modules: dict[str, Module]) -> tuple[Module, ast.Assign] | None:
    """`config.MODEL`, where config is another module of this repo."""
    head = dotted(node.value)
    other = modules.get(mod.imports.get(head or "", ("", 0))[0])
    if other is not None and node.attr in other.consts:
        return other, other.consts[node.attr]
    return None


def resolve_const(name: str, mod: Module,
                  modules: dict[str, Module]) -> tuple[Module, ast.Assign] | None:
    if name in mod.consts:
        return mod, mod.consts[name]
    target = mod.imports.get(name, ("", 0))[0]
    source, _, attr = target.rpartition(".")
    other = modules.get(source)
    if other is not None and attr in other.consts:
        return other, other.consts[attr]
    return None


@dataclass
class Prompt:
    parts: list[str] = field(default_factory=list)
    inputs: list[str] = field(default_factory=list)
    cites: list[str] = field(default_factory=list)
    input_cites: list[str] = field(default_factory=list)
    loaded: list[str] = field(default_factory=list)
    status: str = "observed"

    def worse(self, status: str) -> None:
        order = ["observed", "inferred", "unknown"]
        if order.index(status) > order.index(self.status):
            self.status = status


def describe_value(role: str, node: ast.expr, frame: Frame, out: Prompt,
                   modules: dict[str, Module]) -> None:
    path = frame.mod.path
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        out.parts.append(f"{role}: fixed text")
        out.cites.append(cite(path, node))
    elif isinstance(node, ast.JoinedStr):
        names = list(dict.fromkeys(n.id for v in node.values if isinstance(v, ast.FormattedValue)
                                   for n in ast.walk(v.value) if isinstance(n, ast.Name)))
        out.parts.append(f"{role}: built from {', '.join(names)}" if names else f"{role}: text")
        out.cites.append(cite(path, node))
        for n in names:
            describe_input(n, frame, out, modules)
    elif isinstance(node, ast.Name):
        name = node.id
        if name in frame.bindings:
            expr, outer = frame.bindings[name]
            describe_value(role, expr, outer, out, modules)
            return
        const = resolve_const(name, frame.mod, modules)
        is_param = any(p.arg == name for p in frame.params)
        if not is_param and frame.local(name) is None and const is not None:
            m, assign = const
            out.parts.append(f"{role}: fixed text {name}")
            out.cites.append(cite(m.path, assign))
            return
        out.parts.append(f"{role}: {name}")
        out.cites.append(cite(path, node))
        describe_input(name, frame, out, modules)
    else:
        out.parts.append(f"{role}: {unparse(node, 60)}")
        out.cites.append(cite(path, node))
        out.worse("inferred")


def describe_input(name: str, frame: Frame, out: Prompt, modules: dict[str, Module]) -> None:
    if name in frame.bindings:
        expr, outer = frame.bindings[name]
        if isinstance(expr, ast.Name):
            describe_input(expr.id, outer, out, modules)
        else:
            out.inputs.append(f"{name} = {unparse(expr)}")
            out.input_cites.append(cite(outer.mod.path, expr))
        return
    if any(p.arg == name for p in frame.params) and frame.func is not None:
        out.inputs.append(f"{name} (parameter of {frame.func.name})")
        out.input_cites.append(f"{frame.mod.path}:{frame.func.lineno}")
        return
    local = frame.local(name)
    if local is not None:
        text = f"{name} = {unparse(local.value)}"
        out.inputs.append(text)
        out.input_cites.append(cite(frame.mod.path, local))
        if isinstance(local.value, ast.Call):
            out.loaded.append(text)
        return
    out.inputs.append(f"{name} (not traced)")
    out.worse("inferred")


def keywords(call: ast.Call, func: ast.FunctionDef | ast.AsyncFunctionDef | None,
             given: Iterable[str] = ()) -> list[ast.keyword]:
    """A call's keywords, with the prompt and model of a dict built here and passed as **.
    `given` names what a caller passes that the function itself only takes as **kwargs."""
    out = [kw for kw in call.keywords if kw.arg]
    for kw in call.keywords:
        if kw.arg is None and isinstance(kw.value, ast.Name) and func is not None:
            if func.args.kwarg is not None and func.args.kwarg.arg == kw.value.id:
                out += [ast.keyword(arg=k, value=ast.Name(k, lineno=call.lineno)) for k in given
                        if k in (*PROMPT_ARGS, "model")]
            out += [ast.keyword(arg=k, value=v) for k, v in _built(kw.value.id, func).items()
                    if k in (*PROMPT_ARGS, "model")]
    return out


def extra(frame: Frame) -> list[str]:
    """Names a caller passes that the function does not declare: they are in its **kwargs."""
    return [k for k in frame.bindings if all(p.arg != k for p in frame.params)]


def _entries(node: ast.expr | None) -> dict[str, ast.expr]:
    """The keys of {"a": x} or dict(a=x)."""
    if isinstance(node, ast.Dict):
        return {k.value: v for k, v in zip(node.keys, node.values, strict=True)
                if isinstance(k, ast.Constant) and isinstance(k.value, str)}
    if isinstance(node, ast.Call) and dotted(node.func) == "dict":
        return {k.arg: k.value for k in node.keywords if k.arg}
    return {}


def _built(name: str, func: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, ast.expr]:
    out: dict[str, ast.expr] = {}
    for n in ast.walk(func):
        if isinstance(n, ast.Call) and dotted(n.func) == f"{name}.update":
            out |= _entries(n.args[0] if n.args else None) | {
                k.arg: k.value for k in n.keywords if k.arg}
        if not isinstance(n, (ast.Assign, ast.AnnAssign)) or n.value is None:
            continue
        for t in n.targets if isinstance(n, ast.Assign) else [n.target]:
            if isinstance(t, ast.Name) and t.id == name:
                out |= _entries(n.value)
            elif (isinstance(t, ast.Subscript) and dotted(t.value) == name
                  and isinstance(t.slice, ast.Constant)):
                out[t.slice.value] = n.value
    return out


def prompt_fact(call: ast.Call, frame: Frame, modules: dict[str, Module]) -> Prompt:
    out = Prompt()
    kwargs = {kw.arg: kw.value for kw in keywords(call, frame.func, extra(frame))}
    found = False
    for arg in PROMPT_ARGS:
        node = kwargs.get(arg)
        if node is None:
            continue
        found = True
        messages(arg, node, frame, out, modules)
    if not found:
        out.parts.append("no prompt argument found")
        out.worse("unknown")
    return out


def messages(arg: str, node: ast.expr, frame: Frame, out: Prompt,
             modules: dict[str, Module]) -> None:
    if arg != "messages" and not isinstance(node, (ast.List, ast.Name)):
        describe_value(arg, node, frame, out, modules)
        return
    if isinstance(node, ast.List):
        for elt in node.elts:
            if isinstance(elt, ast.Dict):
                fields = {k.value: v for k, v in zip(elt.keys, elt.values, strict=True)
                          if isinstance(k, ast.Constant)}
                role = fields.get("role")
                role_text = role.value if isinstance(role, ast.Constant) else "message"
                content = fields.get("content")
                if content is not None:
                    describe_value(str(role_text), content, frame, out, modules)
            else:
                out.parts.append(f"message: {unparse(elt, 60)}")
                out.cites.append(cite(frame.mod.path, elt))
                out.worse("inferred")
        return
    if isinstance(node, ast.Name):
        if node.id in frame.bindings:
            expr, outer = frame.bindings[node.id]
            messages(arg, expr, outer, out, modules)
            return
        if any(p.arg == node.id for p in frame.params):
            out.parts.append(f"{arg}: passed in by the caller as `{node.id}`")
            out.cites.append(cite(frame.mod.path, node))
            out.worse("unknown")
            return
        local = frame.local(node.id)
        if local is not None:
            messages(arg, local.value, frame, out, modules)
            return
    describe_value(arg, node, frame, out, modules)


def keyword_fact(call: ast.Call, names: tuple[str, ...], frame: Frame, call_cite: str,
                 missing: str) -> Fact:
    for kw in call.keywords:
        if kw.arg in names:
            value = kw.value
            if isinstance(value, ast.Name) and value.id in frame.bindings:
                expr, outer = frame.bindings[value.id]
                return Fact(value=f"{kw.arg}={unparse(expr)}", status="observed",
                            cite=[cite(outer.mod.path, expr)])
            text = unparse(value) if kw.arg == "response_format" else f"{kw.arg}={unparse(value)}"
            return Fact(value=text, status="observed", cite=[cite(frame.mod.path, value)])
    return Fact(value=missing, status="observed", cite=[call_cite])


# --- after the call: parsing, validation, side effects --------------------------------------

def statement_of(func: ast.AST, call: ast.Call) -> ast.stmt | None:
    best = None
    for node in ast.walk(func):
        if isinstance(node, ast.stmt) and node is not func and any(
                n is call for n in ast.walk(node)):
            if best is None or (node.lineno, -(node.end_lineno or 0)) >= (
                    best.lineno, -(best.end_lineno or 0)):
                best = node
    return best


@dataclass
class After:
    steps: list[str] = field(default_factory=list)
    cites: list[str] = field(default_factory=list)
    validation: list[str] = field(default_factory=list)
    validation_cites: list[str] = field(default_factory=list)
    effects: list[str] = field(default_factory=list)
    effect_cites: list[str] = field(default_factory=list)
    handled: list[str] = field(default_factory=list)
    nulls: list[str] = field(default_factory=list)  # checks for a missing or null answer
    null_cites: list[str] = field(default_factory=list)
    returned: bool = False


def settled(test: ast.expr, frame: Frame) -> bool | None:
    """Whether an if is known to be true or false for this call, such as `json_mode`."""
    if isinstance(test, ast.Constant):
        return bool(test.value)
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        inner = settled(test.operand, frame)
        return None if inner is None else not inner
    if not isinstance(test, ast.Name) or frame.local(test.id) is not None:
        return None
    if test.id in frame.bindings:
        return settled(*frame.bindings[test.id])
    default = frame.default(test.id) if frame.caller is not None else None
    return settled(default, frame) if default is not None else None


def unreached(scope: ast.AST, frame: Frame) -> set[int]:
    """The nodes on the side of an if that this call never takes."""
    out: set[int] = set()
    for n in ast.walk(scope):
        if isinstance(n, (ast.If, ast.IfExp)):
            taken = settled(n.test, frame)
            if taken is None:
                continue
            dead = n.orelse if taken else n.body
            for x in dead if isinstance(dead, list) else [dead]:
                out |= {id(y) for y in ast.walk(x)}
    return out


def own_nodes(stmt: ast.stmt, skip: set[int]) -> Iterator[ast.AST]:
    """The statement and its expressions, without the statements nested in it."""
    todo: list[ast.AST] = [stmt]
    while todo:
        n = todo.pop(0)
        yield n
        todo += [c for c in ast.iter_child_nodes(n)
                 if not isinstance(c, ast.stmt) and id(c) not in skip]


def tool_arguments(node: ast.AST) -> bool:
    """`call.function.arguments` is what the model asks a tool for, not the answer."""
    return any(isinstance(n, ast.Attribute) and n.attr == "arguments" for n in ast.walk(node))


def _names(node: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _takes(n: ast.stmt) -> list[tuple[ast.AST, ast.AST]]:
    """(target, value) for each name a statement fills: assignments, loops and with blocks."""
    if isinstance(n, ast.Assign):
        return [(t, n.value) for t in n.targets]
    if isinstance(n, (ast.For, ast.AsyncFor)):
        return [(n.target, n.iter)]
    if isinstance(n, (ast.With, ast.AsyncWith)):
        return [(i.optional_vars, i.context_expr) for i in n.items if i.optional_vars]
    if isinstance(n, ast.Expr) and isinstance(n.value, ast.Call) and isinstance(
            n.value.func, ast.Attribute) and n.value.func.attr in ("append", "extend"):
        return [(n.value.func.value, a) for a in n.value.args]
    return []


def follow(call: ast.Call, frame: Frame, out: After) -> None:
    """What the function does with the call's result, up to returning it."""
    func = frame.func
    scope: ast.AST = func if func is not None else frame.mod.tree
    stmt = statement_of(scope, call)
    if stmt is None:
        return
    path = frame.mod.path
    for node in ast.walk(scope):
        if isinstance(node, ast.Try) and any(n is call for n in ast.walk(node)) and node.handlers:
            out.handled.append(cite(path, node.handlers[0]))
    skip = unreached(scope, frame)
    streamed = isinstance(stmt, (ast.With, ast.AsyncWith))
    # A block such as `with ... as stream:` holds the code that uses the answer.
    done = (call if hasattr(stmt, "body") else stmt).end_lineno or stmt.lineno
    tracked: set[str] = set()

    def answer(node: ast.AST) -> bool:
        return bool(_names(node) & tracked) or any(n is call for n in ast.walk(node))

    body = [n for n in ast.walk(scope) if isinstance(n, ast.stmt) and n is not scope
            and n is not stmt and n.lineno > done and id(n) not in skip]
    for n in [stmt, *sorted(body, key=lambda s: s.lineno)]:
        here = f"{path}:{n.lineno}"
        nodes = list(own_nodes(n, skip))
        if n is not stmt and not any(isinstance(x, ast.Name) and x.id in tracked for x in nodes):
            continue
        for x in nodes:
            if isinstance(x, ast.comprehension) and answer(x.iter):
                tracked |= _names(x.target)
        for target, value in _takes(n):
            if answer(value) and not tool_arguments(value):
                tracked |= {t.id for t in ast.walk(target) if isinstance(t, ast.Name)}
        for x in nodes:
            if isinstance(x, ast.Call):
                name = dotted(x.func) or ""
                last = name.rpartition(".")[2] if name else (
                    x.func.attr if isinstance(x.func, ast.Attribute) else "")
                if name in ("json.loads", "json.load", "loads") and not any(
                        tool_arguments(a) for a in x.args):
                    add(out.steps, out.cites, "parsed as JSON", here)
                if last in VALIDATORS:
                    add(out.validation, out.validation_cites, f"validated with {last}", here)
                if last in SIDE_EFFECTS and n is not stmt:
                    add(out.effects, out.effect_cites, unparse(x, 60), here)
                if streamed and last in ("write", "print") and any(answer(a) for a in x.args):
                    add(out.steps, out.cites, "written out as it arrives", here)
                if (last == "get" and isinstance(x.func, ast.Attribute)
                        and (dotted(x.func.value) or "").split(".")[0] in tracked):
                    add(out.nulls, out.null_cites,
                        f"reads with {unparse(x, 50)} (a missing key gives None)", here)
            if isinstance(x, ast.Compare) and _is_none_check(x, tracked):
                add(out.nulls, out.null_cites, f"checks {unparse(x, 50)}", here)
            if (isinstance(x, ast.If) and isinstance(x.test, ast.UnaryOp)
                    and isinstance(x.test.op, ast.Not) and isinstance(x.test.operand, ast.Name)
                    and x.test.operand.id in tracked):
                add(out.nulls, out.null_cites, f"checks {unparse(x.test, 50)}", here)
            if (isinstance(x, ast.Subscript) and isinstance(x.slice, ast.Constant)
                    and isinstance(x.slice.value, str) and answer(x.value)):
                add(out.steps, out.cites, f"reads {x.slice.value}", here)
        if isinstance(n, ast.Return) or any(
                isinstance(x, (ast.Yield, ast.YieldFrom)) for x in nodes):
            out.returned = True
            add(out.steps, out.cites, "returned to the caller", here)


def _is_none_check(node: ast.Compare, tracked: set[str]) -> bool:
    sides = [node.left, *node.comparators]
    none = any(isinstance(x, ast.Constant) and x.value is None for x in sides)
    ops = all(isinstance(o, (ast.Is, ast.IsNot, ast.Eq, ast.NotEq)) for o in node.ops)
    names = {n.id for side in sides for n in ast.walk(side) if isinstance(n, ast.Name)}
    return none and ops and bool(names & tracked)


def after_call(f: "Found", frame: Frame) -> After:
    """Follow the answer out of the call and back up through wrappers, while it is returned."""
    after = After()
    inner = frame
    current_call: ast.Call = f.call
    while True:
        follow(current_call, inner, after)
        parent = inner.caller
        if parent is None or not after.returned:
            break
        expr, outer = parent
        after.returned = False
        after.steps = [s for s in after.steps if s != "returned to the caller"]
        inner, current_call = outer, expr
    return after


def add(items: list[str], cites: list[str], text: str, where: str) -> None:
    if text not in items:
        items.append(text)
    if where not in cites:
        cites.append(where)


# --- the whole repo ------------------------------------------------------------------------

@dataclass
class Found:
    mod: Module
    call: ast.Call
    func: ast.FunctionDef | ast.AsyncFunctionDef | None
    api: str
    provider: Fact | None  # None: cannot be traced (a possible call)
    why: str | None = None
    client: tuple[Module, ast.Call] | None = None  # where the client is built, when traced


def enclosing(mod: Module) -> dict[int, ast.FunctionDef | ast.AsyncFunctionDef]:
    """id(call node) -> the innermost function containing it."""
    out: dict[int, ast.FunctionDef | ast.AsyncFunctionDef] = {}

    def visit(node: ast.AST, current) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                visit(child, child)
            else:
                if isinstance(child, ast.Call) and current is not None:
                    out[id(child)] = current
                visit(child, current)

    visit(mod.tree, None)
    return out


def root_call(node: ast.expr) -> ast.Call | None:
    """The call a method chain starts from: `client()` in `client().messages.create`."""
    while isinstance(node, ast.Attribute):
        node = node.value
    return node if isinstance(node, ast.Call) else None


def chain_name(node: ast.expr) -> str | None:
    """`dotted`, but a chain may start from a call: `client().messages.create`."""
    name = dotted(node)
    start = root_call(node)
    if name is not None or start is None:
        return name
    attrs: list[str] = []
    while isinstance(node, ast.Attribute):
        attrs.append(node.attr)
        node = node.value
    head = dotted(start.func)
    return ".".join([f"{head}()", *reversed(attrs)]) if head else None


EMBEDDINGS = ("embeddings", "create")
HTTP_POSTS = {"post", "stream", "request"}


def raw_http_call(call: ast.Call, func: ast.AST | None) -> bool:
    """`httpx.post(url, json={"model": …, "messages": …})`: a model call without an SDK."""
    name = dotted(call.func)
    if name is None or name.rpartition(".")[2] not in HTTP_POSTS:
        return False
    body = next((kw.value for kw in call.keywords if kw.arg == "json"), None)
    if isinstance(body, ast.Name) and func is not None:
        body = next((n.value for n in ast.walk(func) if isinstance(n, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == body.id for t in n.targets)), body)
    if not isinstance(body, ast.Dict):
        return False
    keys = {k.value for k in body.keys if isinstance(k, ast.Constant)}
    return "model" in keys and bool(keys & {"messages", "prompt", "input", "contents"})


def match(call: ast.Call) -> tuple[str, str, bool] | None:
    """(root, api, distinctive) when the call looks like a model call."""
    name = chain_name(call.func)
    if name is None:
        return None
    if name in FUNCTIONS:
        root, _, api = name.partition(".")
        return root, api, True
    parts = tuple(name.split("."))
    for chain, distinctive in METHODS:
        if len(parts) > len(chain) and parts[-len(chain):] == chain:
            return ".".join(parts[: -len(chain)]), ".".join(chain), distinctive
    return None


def find_calls(mod: Module, modules: dict[str, Module], repo_sdks: set[str]) -> list[Found]:
    owners = enclosing(mod)
    found: list[Found] = []
    for node in ast.walk(mod.tree):
        if not isinstance(node, ast.Call):
            continue
        func = owners.get(id(node))
        if isinstance(node.func, ast.Call) and dotted(node.func.func) == "getattr":
            target = node.func.args[0] if node.func.args else None
            root = dotted(target) if target is not None else None
            if root and (root in mod.clients or imported_client(root, mod, modules)):
                found.append(Found(mod, node, func, "unknown", None,
                                   f"calls a method of client `{root}` chosen at runtime with "
                                   "getattr, so the API cannot be read here"))
            continue
        if raw_http_call(node, func):
            found.append(Found(mod, node, func, "http", None,
                               "a model call over plain HTTP, without an SDK. Observatory sees "
                               "it but cannot test it yet"))
            continue
        name = chain_name(node.func) or ""
        if tuple(name.split(".")[-2:]) == EMBEDDINGS and repo_sdks:
            found.append(Found(mod, node, func, "embeddings.create", None,
                               "an embeddings call: it returns numbers, not an answer, so these "
                               "tests do not apply"))
            continue
        hit = match(node)
        if hit is None:
            continue
        root, api, distinctive = hit
        start = root_call(node.func)
        traced = (built_by(start, mod, modules) if start is not None else None
                  ) or trace_client(root, mod, modules, func)
        if traced is not None:
            provider, client = traced
            found.append(Found(mod, node, func, api, provider, client=client))
            continue
        if not distinctive and not repo_sdks & {"Anthropic", "Mistral", "OpenAI"}:
            continue
        found.append(Found(mod, node, func, api, None, untraced_why(root, mod, func)))
    return found


def built_by(start: ast.Call, mod: Module, modules: dict[str, Module]
             ) -> tuple[Fact, tuple[Module, ast.Call]] | None:
    """The client a chain starts from: `Anthropic().messages…`, or `get_client().messages…`
    where get_client is a function of this repo that builds one."""
    where, call = mod, start
    provider = client_provider(mod, start)
    if provider is None:
        hit = resolve_function(start.func, mod, modules)
        if hit is None:
            return None
        where, func = hit
        for node in ast.walk(func):
            if isinstance(node, ast.Call) and client_provider(where, node):
                provider, call = client_provider(where, node), node
                break
    if provider is None:
        return None
    call = client_call(where, call)
    return Fact(value=provider, status="observed", cite=[cite(where.path, call)]), (where, call)


def resolve_function(node: ast.expr, mod: Module, modules: dict[str, Module]
                     ) -> tuple[Module, ast.FunctionDef | ast.AsyncFunctionDef] | None:
    """The function of this repo that a call names, here or in an imported module."""
    name = dotted(node)
    if name is None:
        return None
    head, _, last = name.rpartition(".")
    if not head or head in ("self", "cls"):
        if last in mod.functions:
            return mod, mod.functions[last]
        head, _, last = mod.imports.get(last, ("", 0))[0].rpartition(".")
        other = modules.get(head)
    else:
        other = modules.get(mod.imports.get(head, ("", 0))[0])
    if other is not None and last in other.functions:
        return other, other.functions[last]
    return None


def imported_client(root: str, mod: Module, modules: dict[str, Module]
                    ) -> tuple[str, ast.Call, Module] | None:
    head = root.split(".")[0]
    target = mod.imports.get(head, ("", 0))[0]
    source, _, attr = target.rpartition(".")
    other = modules.get(source)
    if other is not None and attr in other.clients:
        provider, call = other.clients[attr]
        return provider, call, other
    return None


def trace_client(root: str, mod: Module, modules: dict[str, Module],
                 func: ast.FunctionDef | ast.AsyncFunctionDef | None
                 ) -> tuple[Fact, tuple[Module, ast.Call] | None] | None:
    """The provider behind `root`, and where its client is built, if it can be read."""
    if func is not None and any(a.arg == root for a in [*func.args.args, *func.args.kwonlyargs,
                                                         *func.args.posonlyargs]):
        return None
    if func is not None:  # a client built in this function wins over one of the same name elsewhere
        for node in ast.walk(func):
            if (isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)
                    and any(dotted(t) == root for t in node.targets)):
                provider = client_provider(mod, node.value)
                if provider:
                    call = client_call(mod, node.value)
                    return (Fact(value=provider, status="observed", cite=[cite(mod.path, call)]),
                            (mod, call))
    if root in mod.clients:
        provider, call = mod.clients[root]
        return Fact(value=provider, status="observed", cite=[cite(mod.path, call)]), (mod, call)
    if root.startswith("self.") or root.startswith("cls."):
        attr = root.split(".", 1)[1]
        for name, (provider, call) in mod.clients.items():
            if name.split(".")[-1] == attr:
                return (Fact(value=provider, status="observed", cite=[cite(mod.path, call)]),
                        (mod, call))
    hit = imported_client(root, mod, modules)
    if hit is not None:
        provider, call, other = hit
        return (Fact(value=provider, status="observed", cite=[cite(other.path, call)]),
                (other, call))
    target, line = mod.imports.get(root, ("", 0))
    for sdk, provider in SDKS.items():
        if target == sdk or target.startswith(sdk + "."):
            return Fact(value=provider, status="observed", cite=[f"{mod.path}:{line}"]), None
    sdks = mod.sdk_imports()
    if len(sdks) == 1:
        provider, (_, line) = next(iter(sdks.items()))
        return (Fact(value=provider, status="inferred", cite=[f"{mod.path}:{line}"],
                     note=f"`{root}` is not traced to a client; this file imports one SDK"),
                None)
    return None


def untraced_why(root: str, mod: Module,
                 func: ast.FunctionDef | ast.AsyncFunctionDef | None) -> str:
    if func is not None and any(a.arg == root for a in [*func.args.args, *func.args.kwonlyargs,
                                                         *func.args.posonlyargs]):
        return (f"the client comes from parameter `{root}` of {func.name}, so its provider and "
                "settings cannot be read here; whoever calls it decides")
    return (f"`{root}` is not traced to a client from a known SDK, so the provider is unknown; "
            "reading where it is created would settle it")


def possible(f: Found) -> Possible:
    return Possible(path=f.mod.path, line=f.call.lineno,
                    function=f.func.name if f.func else None, why=f.why or "")


def call_site(f: Found, frame: Frame, modules: dict[str, Module]) -> CallSite:
    path = f.mod.path
    here = f"{path}:{f.call.lineno}"
    kwargs = {kw.arg: kw.value for kw in keywords(f.call, frame.func, extra(frame))}
    model = model_fact(kwargs.get("model"), frame, here, modules)
    p = prompt_fact(f.call, frame, modules)
    prompt = Fact(value="; ".join(p.parts), status=p.status,  # type: ignore[arg-type]
                  cite=list(dict.fromkeys(p.cites)))
    inputs = Fact(value="; ".join(dict.fromkeys(p.inputs)) or "none: the prompt is fixed",
                  status="observed" if p.inputs or p.status == "observed" else "inferred",
                  cite=list(dict.fromkeys(p.input_cites)),
                  note=("loaded at runtime: " + "; ".join(p.loaded)) if p.loaded else None)
    fmt = keyword_fact(f.call, FORMAT_ARGS, frame, here, "not set: free text")
    after = after_call(f, frame)
    order = {"parsed as JSON": 0, "returned to the caller": 2}
    steps = sorted(after.steps, key=lambda x: order.get(x, 1))
    downstream = Fact(value="; ".join(steps) or "not used after the call",
                      status="observed" if steps else "inferred",
                      cite=after.cites or [here])
    validation = (Fact(value="; ".join(after.validation), status="observed",
                       cite=after.validation_cites)
                  if after.validation else
                  Fact(value="none in this function", status="observed", cite=[here],
                       note="callers are not checked"
                       + (f"; errors are caught at {', '.join(after.handled)}"
                          if after.handled else "")))
    retries = retry_fact(f, frame, here)
    effects = (Fact(value="; ".join(after.effects), status="observed", cite=after.effect_cites)
               if after.effects else
               Fact(value="none in this function", status="observed", cite=[here],
                    note="callers are not checked"))
    return CallSite(path=path, line=f.call.lineno, function=f.func.name if f.func else None,
                    kind=f.mod.kind, provider=f.provider or Fact(value="unknown",
                                                                  status="unknown"),
                    api=f.api, model=model, prompt=prompt, inputs=inputs, response_format=fmt,
                    downstream=downstream, validation=validation, retries=retries,
                    side_effects=effects)


def retry_fact(f: Found, frame: Frame, here: str) -> Fact:
    frames = []
    cur: Frame | None = frame
    while cur is not None:
        frames.append(cur)
        cur = cur.caller[1] if cur.caller else None
    for fr in frames:
        if fr.func is None:
            continue
        for d in fr.func.decorator_list:
            text = unparse(d)
            if "retry" in text.lower() or "backoff" in text.lower():
                return Fact(value=f"@{text} on {fr.func.name}", status="observed",
                            cite=[cite(fr.mod.path, d)])
    if f.client is not None:
        mod, call = f.client
        for kw in call.keywords:
            if kw.arg == "max_retries":
                return Fact(value=f"client max_retries={unparse(kw.value)}",
                            status="observed", cite=[cite(mod.path, kw.value)])
    if frame.func is not None:
        for node in ast.walk(frame.func):
            if isinstance(node, (ast.For, ast.While)) and any(
                    n is f.call for n in ast.walk(node)):
                return Fact(value=f"called inside a loop at line {node.lineno}",
                            status="inferred", cite=[cite(frame.mod.path, node)],
                            note="the loop may retry; read it to confirm")
    return Fact(value="none in this function", status="unknown", cite=[here],
                note="the SDK client may retry by default, and callers are not checked")
