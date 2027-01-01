"""TypeScript and JavaScript: model calls and the facts around them, read with tree-sitter.

The same rules as the Python reader: parse only, never import, run or install anything. A call
is recognised by its method chain on a client built from a known SDK, or as a Vercel AI SDK
function. Facts are resolved through constants, environment reads (by variable name only),
locals, parameters and, for wrappers, what callers pass. Whatever cannot be read is unknown.
"""

import os
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

import tree_sitter_typescript as tst
from tree_sitter import Language, Node, Parser

from observatory.discovery import shared_ts
from observatory.discovery.inventory import (
    CallSite,
    Fact,
    Kind,
    Possible,
    Workload,
    reaches,
)
from observatory.discovery.python import (
    EXAMPLE_PARTS,
    METHODS,
    SIDE_EFFECTS,
    TEST_PARTS,
    After,
    Prompt,
    add,
)
from observatory.discovery.shared import is_shared

TS_LANG = Language(tst.language_typescript())
TSX_LANG = Language(tst.language_tsx())

SDKS = {
    "openai": "OpenAI", "@anthropic-ai/sdk": "Anthropic", "@google/genai": "Google Gemini",
    "@google/generative-ai": "Google Gemini", "@mistralai/mistralai": "Mistral",
    "groq-sdk": "Groq", "together-ai": "Together", "cohere-ai": "Cohere", "ollama": "Ollama",
}
CLASS_PROVIDERS = {"AzureOpenAI": "Azure OpenAI", "AnthropicBedrock": "Anthropic on Bedrock",
                   "AnthropicVertex": "Anthropic on Vertex"}
AI_SDK = "ai"
AI_FUNCTIONS = {"generateText", "generateObject", "streamText", "streamObject"}
AI_PROVIDERS = {
    "@ai-sdk/openai": "OpenAI", "@ai-sdk/anthropic": "Anthropic", "@ai-sdk/google": "Google Gemini",
    "@ai-sdk/mistral": "Mistral", "@ai-sdk/groq": "Groq", "@ai-sdk/togetherai": "Together",
    "@ai-sdk/azure": "Azure OpenAI", "@ai-sdk/amazon-bedrock": "Amazon Bedrock",
    "@openrouter/ai-sdk-provider": "OpenRouter",
}
PROMPT_KEYS = ("system", "messages", "input", "instructions", "prompt", "contents")
FORMAT_KEYS = ("response_format", "text", "tools", "tool_choice", "schema", "output",
               "responseFormat")
VALIDATE_METHODS = {"parse", "safeParse", "parseAsync", "safeParseAsync", "validate",
                    "validateSync"}
FUNC_TYPES = {"function_declaration", "generator_function_declaration", "function_expression",
              "function", "arrow_function", "method_definition"}
WRAPPED = {"await_expression", "parenthesized_expression", "as_expression", "non_null_expression",
           "satisfies_expression"}
LOGGERS = ("console", "logger", "log", "Sentry")
TEST_NAME = re.compile(r"\.(test|spec)\.[cm]?[jt]sx?$")
EXTENSIONS = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")


# --- syntax helpers ------------------------------------------------------------------------

def txt(n: Node) -> str:
    return n.text.decode("utf-8", "replace") if n.text is not None else ""


def short(n: Node, limit: int = 80) -> str:
    text = re.sub(r"\s+", " ", txt(n))
    return text if len(text) <= limit else text[: limit - 1] + "…"


def line(n: Node) -> int:
    return n.start_point[0] + 1


def cite(path: str, n: Node) -> str:
    first, last = n.start_point[0] + 1, n.end_point[0] + 1
    return f"{path}:{first}" if first == last else f"{path}:{first}-{last}"


def nodes(n: Node) -> Iterator[Node]:
    """Every node under `n`, in source order."""
    stack = [n]
    while stack:
        x = stack.pop()
        yield x
        stack.extend(reversed(x.children))


def unwrap(n: Node) -> Node:
    while n.type in WRAPPED and n.named_children:
        n = n.named_children[0]
    return n


def string_value(n: Node) -> str | None:
    n = unwrap(n)
    if n.type == "string" or (n.type == "template_string" and not any(
            c.type == "template_substitution" for c in n.children)):
        return "".join(txt(c) for c in n.named_children
                       if c.type in ("string_fragment", "escape_sequence"))
    return None


def dotted(n: Node) -> str | None:
    if n.type in ("identifier", "this", "property_identifier", "shorthand_property_identifier"):
        return txt(n)
    if n.type == "non_null_expression" and n.named_children:
        return dotted(n.named_children[0])
    if n.type == "member_expression":
        obj, prop = n.child_by_field_name("object"), n.child_by_field_name("property")
        head = dotted(obj) if obj is not None else None
        if head is not None and prop is not None:
            return f"{head}.{txt(prop)}"
    return None


def names_in(n: Node) -> set[str]:
    return {txt(x) for x in nodes(n) if x.type in ("identifier", "shorthand_property_identifier")}


def props(obj: Node | None) -> dict[str, Node]:
    out: dict[str, Node] = {}
    if obj is None or obj.type != "object":
        return out
    for c in obj.named_children:
        if c.type == "pair":
            k, v = c.child_by_field_name("key"), c.child_by_field_name("value")
            if k is not None and v is not None:
                out[string_value(k) if k.type == "string" else txt(k)] = v  # type: ignore[index]
        elif c.type == "shorthand_property_identifier":
            out[txt(c)] = c
    return out


def first_object(call: Node) -> Node | None:
    args = call.child_by_field_name("arguments")
    if args is None:
        return None
    for a in args.named_children:
        a = unwrap(a)
        return a if a.type == "object" else None
    return None


def fname(fn: Node | None) -> str | None:
    if fn is None:
        return None
    name = fn.child_by_field_name("name")
    if name is not None and fn.type != "arrow_function":
        return txt(name)
    p = fn.parent
    if p is not None and p.type in ("variable_declarator", "public_field_definition", "pair"):
        key = p.child_by_field_name("name") or p.child_by_field_name("key")
        return txt(key) if key is not None else None
    return None


def named_function(n: Node) -> Node | None:
    p = n.parent
    while p is not None:
        if p.type in FUNC_TYPES and fname(p):
            return p
        p = p.parent
    return None


def enclosing_params(n: Node) -> set[str]:
    out: set[str] = set()
    p = n.parent
    while p is not None:
        if p.type in FUNC_TYPES:
            out |= {name for name, _, _ in params(p)}
        p = p.parent
    return out


def params(fn: Node | None) -> list[tuple[str, Node | None, Node]]:
    if fn is None:
        return []
    single = fn.child_by_field_name("parameter")
    if single is not None:
        return [(txt(single), None, single)]
    ps = fn.child_by_field_name("parameters")
    out: list[tuple[str, Node | None, Node]] = []
    for c in ps.named_children if ps is not None else []:
        if c.type in ("required_parameter", "optional_parameter"):
            pat, val = c.child_by_field_name("pattern"), c.child_by_field_name("value")
            if pat is not None and pat.type == "identifier":
                out.append((txt(pat), val, c))
        elif c.type == "identifier":
            out.append((txt(c), None, c))
        elif c.type == "assignment_pattern":
            left, right = c.child_by_field_name("left"), c.child_by_field_name("right")
            if left is not None and left.type == "identifier":
                out.append((txt(left), right, c))
    return out


def param_slots(fn: Node | None) -> dict[str, tuple[int, str | None]]:
    """Each parameter's position, and its key when it is taken out of an object:
    `({ prompt, model: m }) => …` gives prompt: (0, "prompt") and m: (0, "model")."""
    if fn is None:
        return {}
    single, ps = fn.child_by_field_name("parameter"), fn.child_by_field_name("parameters")
    if single is not None:
        return {txt(single): (0, None)}
    out: dict[str, tuple[int, str | None]] = {}
    at = 0
    for c in ps.named_children if ps is not None else []:
        if c.type == "comment":
            continue
        pat = c.child_by_field_name("pattern") or c.child_by_field_name("left") or c
        if pat.type == "identifier":
            out[txt(pat)] = (at, None)
        for k in pat.named_children if pat.type == "object_pattern" else []:
            key = k.child_by_field_name("key")
            value = k.child_by_field_name("value") or k.child_by_field_name("left") or k
            value = value.child_by_field_name("left") or value
            if value.type in ("identifier", "shorthand_property_identifier_pattern"):
                out[txt(value)] = (at, txt(key) if key is not None else txt(value))
        at += 1
    return out


def param_names(fn: Node | None) -> set[str]:
    return set(param_slots(fn))


# --- modules -------------------------------------------------------------------------------

@dataclass
class TsModule:
    path: str
    source: str
    root: Node
    kind: Kind
    partial: bool
    imports: dict[str, tuple[str, str, int]] = field(default_factory=dict)  # local -> spec, name
    consts: dict[str, Node] = field(default_factory=dict)  # top-level name -> declarator
    functions: dict[str, Node] = field(default_factory=dict)
    exported: set[str] = field(default_factory=set)
    clients: dict[str, tuple[str, Node]] = field(default_factory=dict)  # name -> new_expression
    # export { a as b } from "./x" gives (("b", "a"), "./x"); export * gives (None, "./x")
    reexports: list[tuple[tuple[str, str] | None, str]] = field(default_factory=list)
    index: Any = None  # its calls and classes by name, filled when first needed

    def sdk_imports(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for spec, _, ln in self.imports.values():
            provider = SDKS.get(spec) or AI_PROVIDERS.get(spec)
            if provider:
                out.setdefault(provider, ln)
        return out


def kind_of(path: str, source: str) -> Kind:
    parts = set(PurePosixPath(path).parts[:-1])
    if TEST_PARTS & parts or "e2e" in parts or TEST_NAME.search(path):
        return "test"
    if EXAMPLE_PARTS & parts:
        return "example"
    if "__mocks__" in parts or "vi.mock(" in source or "jest.mock(" in source:
        return "mock"
    return "production"


def load(root: Path, rel: str) -> TsModule:
    data = (root / rel).read_bytes()
    lang = TS_LANG if rel.endswith((".ts", ".mts", ".cts")) else TSX_LANG
    tree = Parser(lang).parse(data)
    source = data.decode("utf-8", "replace")
    mod = TsModule(rel, source, tree.root_node, kind_of(rel, source), tree.root_node.has_error)
    for top in tree.root_node.named_children:
        node, exported = top, False
        if node.type == "export_statement":
            exported = True
            decl = node.child_by_field_name("declaration")
            if decl is None:
                _reexports(mod, node)
                mod.exported |= {txt(s.child_by_field_name("name")) for s in nodes(node)  # type: ignore[arg-type]
                                 if s.type == "export_specifier"
                                 and s.child_by_field_name("name") is not None}
                continue
            node = decl
        if node.type == "import_statement":
            _imports(mod, node)
        elif node.type in ("function_declaration", "generator_function_declaration"):
            name = fname(node)
            if name:
                mod.functions[name] = node
                if exported:
                    mod.exported.add(name)
        elif node.type in ("lexical_declaration", "variable_declaration"):
            for d in node.named_children:
                if d.type != "variable_declarator":
                    continue
                name_node, value = d.child_by_field_name("name"), d.child_by_field_name("value")
                if name_node is None or name_node.type != "identifier":
                    continue
                name = txt(name_node)
                if value is not None and unwrap(value).type in FUNC_TYPES:
                    mod.functions[name] = unwrap(value)
                else:
                    mod.consts[name] = d
                if exported:
                    mod.exported.add(name)
        elif node.type in ("class_declaration", "abstract_class_declaration"):
            if exported:
                mod.exported.add(txt(node.child_by_field_name("name")))  # type: ignore[arg-type]
            for m in nodes(node):
                if m.type == "method_definition" and fname(m):
                    mod.functions.setdefault(fname(m), m)  # type: ignore[arg-type]
    for n in nodes(tree.root_node):
        target = value = None
        if n.type == "variable_declarator":
            target, value = n.child_by_field_name("name"), n.child_by_field_name("value")
        elif n.type == "assignment_expression":
            target, value = n.child_by_field_name("left"), n.child_by_field_name("right")
        elif n.type == "public_field_definition":
            target, value = n.child_by_field_name("name"), n.child_by_field_name("value")
        if target is None or value is None or unwrap(value).type != "new_expression":
            continue
        provider = client_provider(mod, unwrap(value))
        name = dotted(target)
        if provider and name:
            if n.type == "public_field_definition":
                name = f"this.{name}"
            mod.clients[name] = (provider, unwrap(value))
    return mod


def _reexports(mod: TsModule, node: Node) -> None:
    src = node.child_by_field_name("source")
    spec = string_value(src) if src is not None else None
    named = [s for s in nodes(node) if s.type == "export_specifier"]
    for s in named if spec else []:
        name = s.child_by_field_name("name")
        alias = s.child_by_field_name("alias") or name
        mod.reexports.append(((txt(alias), txt(name)), spec))  # type: ignore[arg-type]
    if spec and not named:
        mod.reexports.append((None, spec))


def _imports(mod: TsModule, node: Node) -> None:
    src = node.child_by_field_name("source")
    spec = string_value(src) if src is not None else None
    if spec is None:
        return
    ln = line(node)
    for clause in node.named_children:
        if clause.type != "import_clause":
            continue
        for c in clause.named_children:
            if c.type == "identifier":
                mod.imports[txt(c)] = (spec, "default", ln)
            elif c.type == "named_imports":
                for s in c.named_children:
                    if s.type != "import_specifier":
                        continue
                    name, alias = s.child_by_field_name("name"), s.child_by_field_name("alias")
                    if name is not None:
                        mod.imports[txt(alias or name)] = (spec, txt(name), ln)
            elif c.type == "namespace_import":
                for i in c.named_children:
                    if i.type == "identifier":
                        mod.imports[txt(i)] = (spec, "*", ln)


def client_provider(mod: TsModule, new: Node) -> str | None:
    ctor = new.child_by_field_name("constructor")
    name = dotted(ctor) if ctor is not None else None
    if not name:
        return None
    imp = mod.imports.get(name.split(".")[0])
    if imp is None or imp[0] not in SDKS:
        return None
    return CLASS_PROVIDERS.get(name.split(".")[-1], SDKS[imp[0]])


def resolve_module(mod: TsModule, spec: str, modules: dict[str, "TsModule"]) -> "TsModule | None":
    if spec.startswith(("@/", "~/")):  # the usual short names for the app's own folder
        above = [*PurePosixPath(mod.path).parents]
        return next((m for p in above for folder in (p, p / "src") if (
            m := _file(f"{folder}/{spec[2:]}", modules))), None)
    if not spec.startswith("."):
        return None
    return _file(os.path.join(os.path.dirname(mod.path), spec), modules)


def _file(path: str, modules: dict[str, "TsModule"]) -> "TsModule | None":
    base = os.path.normpath(path).replace(os.sep, "/")
    stem = re.sub(r"\.[cm]?jsx?$", "", base)
    for cand in (base, *(b + e for b in (base, stem) for e in EXTENSIONS),
                 *(f"{base}/index{e}" for e in EXTENSIONS)):
        if cand in modules:
            return modules[cand]
    return None


# --- frames and values ---------------------------------------------------------------------

@dataclass
class TsFrame:
    mod: TsModule
    func: Node | None
    bindings: dict[str, tuple[Node, "TsFrame"]] = field(default_factory=dict)
    caller: tuple[Node, "TsFrame"] | None = None
    upto: int = 10**12  # only declarations before this byte count

    def is_param(self, name: str) -> bool:
        return name in param_slots(self.func)

    def default(self, name: str) -> Node | None:
        return next((d for p, d, _ in params(self.func) if p == name), None)

    def local(self, name: str) -> Node | None:
        if self.func is None:
            return None
        found = None
        for n in nodes(self.func):
            if n.type == "variable_declarator" and n.start_byte < self.upto:
                target = n.child_by_field_name("name")
                if target is not None and target.type == "identifier" and txt(target) == name:
                    found = n
        return found.child_by_field_name("value") if found is not None else None


def resolve_const(name: str, mod: TsModule, modules: dict[str, TsModule]
                  ) -> tuple[TsModule, Node] | None:
    if name in mod.consts:
        return mod, mod.consts[name]
    imp = mod.imports.get(name)
    if imp is not None:
        other = resolve_module(mod, imp[0], modules)
        if other is not None and imp[1] in other.consts:
            return other, other.consts[imp[1]]
    return None


def env_read(n: Node) -> tuple[str, str | None] | None:
    n = unwrap(n)
    if n.type == "binary_expression":
        op = n.child_by_field_name("operator")
        left, right = n.child_by_field_name("left"), n.child_by_field_name("right")
        if op is not None and txt(op) in ("??", "||") and left is not None and right is not None:
            inner = env_read(left)
            if inner is not None:
                return inner[0], string_value(right)
    name = dotted(n)
    for prefix in ("process.env.", "import.meta.env.", "Bun.env."):
        if name and name.startswith(prefix):
            return name[len(prefix):], None
    if n.type == "subscript_expression":
        obj, idx = n.child_by_field_name("object"), n.child_by_field_name("index")
        if obj is not None and dotted(obj) == "process.env" and idx is not None:
            var = string_value(idx)
            if var:
                return var, None
    return None


def ai_provider(n: Node, mod: TsModule, modules: dict[str, TsModule]
                ) -> tuple[str, int] | None:
    """For `openai("gpt-5")` from an AI SDK provider package: (provider, import line)."""
    n = unwrap(n)
    if n.type != "call_expression":
        return None
    fn = n.child_by_field_name("function")
    name = dotted(fn) if fn is not None else None
    if not name:
        return None
    head = name.split(".")[0]
    imp = mod.imports.get(head)
    if imp is not None and imp[0] in AI_PROVIDERS:
        return AI_PROVIDERS[imp[0]], imp[2]
    const = resolve_const(head, mod, modules)
    if const is not None:
        m, decl = const
        value = decl.child_by_field_name("value")
        if value is not None:
            return ai_provider(value, m, modules)
    return None


def model_fact(n: Node | None, frame: TsFrame, here: str, modules: dict[str, TsModule],
               note: str | None = None) -> Fact:
    if n is None:
        return Fact(value="not set in the call", status="unknown", cite=[here],
                    note="no model argument")
    n = unwrap(n)
    where = cite(frame.mod.path, n)
    s = string_value(n)
    if s is not None:
        return Fact(value=s, status="observed", cite=[where], note=note)
    env = env_read(n)
    if env is not None:
        var, fallback = env
        if fallback is not None:
            return Fact(value=fallback, status="unknown", cite=[where],
                        note=f"the environment variable {var} decides at runtime; "
                             f"'{fallback}' is only the fallback")
        return Fact(value="unknown", status="unknown", cite=[where],
                    note=f"set at runtime by the environment variable {var}")
    if n.type == "call_expression" and ai_provider(n, frame.mod, modules) is not None:
        args = n.child_by_field_name("arguments")
        first = args.named_children[0] if args is not None and args.named_children else None
        return model_fact(first, frame, here, modules, note)
    if n.type in ("identifier", "shorthand_property_identifier"):
        name = txt(n)
        if name in frame.bindings:
            expr, outer = frame.bindings[name]
            return model_fact(expr, outer, here, modules, note)
        if frame.is_param(name):
            d = frame.default(name)
            if d is not None:
                return model_fact(d, frame, here, modules,
                                  f"default of parameter `{name}`; a caller may pass another")
            return Fact(value="unknown", status="unknown", cite=[where],
                        note=f"passed in by the caller as `{name}`")
        value = frame.local(name)
        if value is not None:
            return model_fact(value, frame, here, modules, note)
        const = resolve_const(name, frame.mod, modules)
        if const is not None:
            m, decl = const
            return model_fact(decl.child_by_field_name("value"), TsFrame(m, None), here,
                              modules, note)
    return Fact(value=short(n), status="unknown", cite=[where], note="computed at runtime")


# --- prompt and inputs ---------------------------------------------------------------------

def describe_value(role: str, n: Node, frame: TsFrame, out: Prompt,
                   modules: dict[str, TsModule]) -> None:
    n = unwrap(n)
    path = frame.mod.path
    if string_value(n) is not None:
        out.parts.append(f"{role}: fixed text")
        out.cites.append(cite(path, n))
    elif n.type == "template_string":
        found: list[str] = []
        for sub in (c for c in n.children if c.type == "template_substitution"):
            for x in nodes(sub):
                head = x.parent is None or x.parent.type != "member_expression" \
                    or x.parent.child_by_field_name("object") == x
                if x.type == "identifier" and head:
                    found.append(txt(x))
        names = list(dict.fromkeys(found))
        out.parts.append(f"{role}: built from {', '.join(names)}" if names else f"{role}: text")
        out.cites.append(cite(path, n))
        for name in names:
            describe_input(name, frame, out, modules)
    elif n.type in ("identifier", "shorthand_property_identifier"):
        name = txt(n)
        if name in frame.bindings:
            expr, outer = frame.bindings[name]
            describe_value(role, expr, outer, out, modules)
            return
        const = resolve_const(name, frame.mod, modules)
        if not frame.is_param(name) and frame.local(name) is None and const is not None:
            m, decl = const
            out.parts.append(f"{role}: fixed text {name}")
            out.cites.append(cite(m.path, decl))
            return
        out.parts.append(f"{role}: {name}")
        out.cites.append(cite(path, n))
        describe_input(name, frame, out, modules)
    else:
        out.parts.append(f"{role}: {short(n, 60)}")
        out.cites.append(cite(path, n))
        out.worse("inferred")


def describe_input(name: str, frame: TsFrame, out: Prompt, modules: dict[str, TsModule]) -> None:
    if name in frame.bindings:
        expr, outer = frame.bindings[name]
        if unwrap(expr).type == "identifier":
            describe_input(txt(unwrap(expr)), outer, out, modules)
        else:
            out.inputs.append(f"{name} = {short(expr)}")
            out.input_cites.append(cite(outer.mod.path, expr))
        return
    if frame.is_param(name) and frame.func is not None:
        out.inputs.append(f"{name} (parameter of {fname(frame.func)})")
        out.input_cites.append(f"{frame.mod.path}:{line(frame.func)}")
        return
    value = frame.local(name)
    if value is not None:
        text = f"{name} = {short(value)}"
        out.inputs.append(text)
        out.input_cites.append(cite(frame.mod.path, value))
        if unwrap(value).type == "call_expression":
            out.loaded.append(text)
        return
    out.inputs.append(f"{name} (not traced)")
    out.worse("inferred")


def messages(key: str, n: Node, frame: TsFrame, out: Prompt, modules: dict[str, TsModule]) -> None:
    n = unwrap(n)
    if key != "messages" and n.type not in ("array", "identifier"):
        describe_value(key, n, frame, out, modules)
        return
    if n.type == "array":
        for elt in n.named_children:
            elt = unwrap(elt)
            if elt.type == "object":
                fields = props(elt)
                role = fields.get("role")
                role_text = (string_value(role) if role is not None else None) or "message"
                content = fields.get("content")
                if content is not None:
                    describe_value(role_text, content, frame, out, modules)
            else:
                out.parts.append(f"message: {short(elt, 60)}")
                out.cites.append(cite(frame.mod.path, elt))
                out.worse("inferred")
        return
    if n.type == "identifier":
        name = txt(n)
        if name in frame.bindings:
            expr, outer = frame.bindings[name]
            messages(key, expr, outer, out, modules)
            return
        if frame.is_param(name):
            out.parts.append(f"{key}: passed in by the caller as `{name}`")
            out.cites.append(cite(frame.mod.path, n))
            out.worse("unknown")
            return
        value = frame.local(name)
        if value is not None:
            messages(key, value, frame, out, modules)
            return
    describe_value(key, n, frame, out, modules)


def prompt_fact(obj: dict[str, Node], frame: TsFrame, modules: dict[str, TsModule]) -> Prompt:
    out = Prompt()
    found = False
    for key in PROMPT_KEYS:
        if key in obj:
            found = True
            messages(key, obj[key], frame, out, modules)
    if not found:
        out.parts.append("no prompt argument found")
        out.worse("unknown")
    return out


# --- after the call ------------------------------------------------------------------------

@dataclass
class TsAfter(After):
    wrappers: list[Node] = field(default_factory=list)  # calls the model call is passed through
    validators: list[tuple[str, TsModule]] = field(default_factory=list)  # schema names
    tracked: set[str] = field(default_factory=set)


STATEMENTS = ("_statement", "lexical_declaration", "variable_declaration")


def is_statement(n: Node) -> bool:
    return n.type.endswith(STATEMENTS[0]) or n.type in STATEMENTS[1:]


def consume(x: Node, path: str, out: TsAfter, parsed: set[str], mod: TsModule) -> None:
    """Record what one node does with the answer."""
    here = f"{path}:{line(x)}"
    if x.type == "call_expression":
        fn = x.child_by_field_name("function")
        name = dotted(fn) if fn is not None else None
        last = (name or "").rpartition(".")[2]
        if name == "JSON.parse":
            add(out.steps, out.cites, "parsed as JSON", here)
        elif last in VALIDATE_METHODS and name:
            add(out.validation, out.validation_cites, f"validated with {name}", here)
            out.validators.append((name.rpartition(".")[0], mod))
        elif last in SIDE_EFFECTS or name == "fetch":
            add(out.effects, out.effect_cites, short(x, 60), here)
    elif x.type == "binary_expression":
        op = x.child_by_field_name("operator")
        left, right = x.child_by_field_name("left"), x.child_by_field_name("right")
        if op is None or left is None or right is None:
            return
        o = txt(op)
        sides = (left, right)
        nullish = any(s.type in ("null", "undefined") or txt(s) == "undefined" for s in sides)
        if o in ("===", "==", "!==", "!=") and nullish and names_in(x) & out.tracked:
            add(out.nulls, out.null_cites, f"checks {short(x, 50)}", here)
        elif o == "??" and names_in(left) & out.tracked:
            add(out.nulls, out.null_cites,
                f"defaults with {short(x, 50)} (a missing value becomes the default)", here)
    elif x.type == "unary_expression" and txt(x).startswith("!") and x.parent is not None \
            and x.parent.type == "parenthesized_expression" and names_in(x) & out.tracked:
        add(out.nulls, out.null_cites, f"checks {short(x, 50)}", here)
    elif x.type == "member_expression":
        obj, prop = x.child_by_field_name("object"), x.child_by_field_name("property")
        if obj is not None and prop is not None and obj.type == "identifier" and txt(obj) in parsed:
            add(out.steps, out.cites, f"reads {txt(prop)}", here)


def follow(call: Node, frame: TsFrame, out: TsAfter, answer: bool = False) -> None:
    """What the function does with the call's result. `answer`: the result is already the
    parsed answer (the call is to the workload's entry, from a caller)."""
    path = frame.mod.path
    n = call
    target: Node | None = None
    parsed: set[str] = set()
    while True:
        p = n.parent
        if p is None:
            break
        if p.type in WRAPPED:
            n = p
            continue
        if p.type == "arrow_function" and p.child_by_field_name("body") == n:
            n = p
            continue
        if p.type == "return_statement":
            fn = named_or_anon(p)
            if fn is not None and not fname(fn) and fn.parent is not None \
                    and fn.parent.type == "arguments":
                n = fn
                continue
        if p.type == "arguments":
            outer = p.parent
            if outer is None:
                break
            if n.type in FUNC_TYPES:
                out.wrappers.append(outer)
            else:
                consume(outer, path, out, parsed, frame.mod)
            n = outer
            continue
        if p.type == "statement_block" and n.type in FUNC_TYPES:
            break
        target = p
        break
    if target is None:
        return
    stmt = target
    while not is_statement(stmt) and stmt.parent is not None:
        stmt = stmt.parent
    if target.type == "variable_declarator":
        name = target.child_by_field_name("name")
        if name is not None:
            got = {txt(x) for x in nodes(name)
                   if x.type in ("identifier", "shorthand_property_identifier_pattern")}
            out.tracked |= got
            if answer or "parsed as JSON" in out.steps or out.validation:
                parsed |= got
    elif target.type == "return_statement":
        out.returned = True
        add(out.steps, out.cites, "returned to the caller", f"{path}:{line(target)}")
    elif target.type == "assignment_expression":
        left = target.child_by_field_name("left")
        if left is not None and left.type == "identifier":
            out.tracked.add(txt(left))
    scope = frame.func if frame.func is not None else frame.mod.root
    later = sorted((s for s in nodes(scope) if is_statement(s) and s.start_byte >= stmt.end_byte),
                   key=lambda s: s.start_byte)
    for s in later:
        if not names_in(s) & out.tracked:
            continue
        if s.type in ("lexical_declaration", "variable_declaration"):
            for d in s.named_children:
                value, name = d.child_by_field_name("value"), d.child_by_field_name("name")
                if d.type == "variable_declarator" and value is not None and name is not None \
                        and names_in(value) & out.tracked:
                    got = {txt(x) for x in nodes(name) if x.type in (
                        "identifier", "shorthand_property_identifier_pattern")}
                    out.tracked |= got
                    if answer or any(dotted(c.child_by_field_name("function")) == "JSON.parse"  # type: ignore[arg-type]
                                     or (dotted(c.child_by_field_name("function")) or "")  # type: ignore[arg-type]
                                     .rpartition(".")[2] in VALIDATE_METHODS
                                     for c in nodes(value) if c.type == "call_expression"):
                        parsed |= got
        for x in nodes(s):
            if x is not s and is_statement(x):
                continue
            consume(x, path, out, parsed, frame.mod)
        if s.type == "return_statement":
            out.returned = True
            add(out.steps, out.cites, "returned to the caller", f"{path}:{line(s)}")


def named_or_anon(n: Node) -> Node | None:
    p = n.parent
    while p is not None:
        if p.type in FUNC_TYPES:
            return p
        p = p.parent
    return None


def after_call(f: "TsFound", frame: TsFrame) -> TsAfter:
    after = TsAfter()
    inner, current = frame, f.call
    while True:
        follow(current, inner, after)
        if inner.caller is None or not after.returned:
            break
        call, outer = inner.caller
        after.returned = False
        after.steps = [s for s in after.steps if s != "returned to the caller"]
        after.tracked = set()
        inner, current = outer, call
    return after


# --- finding calls -------------------------------------------------------------------------

@dataclass
class TsFound:
    mod: TsModule
    call: Node
    func: Node | None
    api: str
    provider: Fact | None
    why: str | None = None
    client: tuple[TsModule, Node] | None = None


def match(mod: TsModule, call: Node) -> tuple[str, str, bool] | None:
    fn = call.child_by_field_name("function")
    name = dotted(fn) if fn is not None else None
    if not name:
        return None
    parts = tuple(name.split("."))
    imp = mod.imports.get(parts[0])
    if len(parts) == 1 and imp is not None and imp[0] == AI_SDK and imp[1] in AI_FUNCTIONS:
        return "", imp[1], True
    if len(parts) == 2 and imp is not None and imp[0] == "ollama" and parts[1] in ("chat",
                                                                                  "generate"):
        return parts[0], parts[1], True
    for chain, distinctive in METHODS:
        if len(parts) > len(chain) and parts[-len(chain):] == chain:
            return ".".join(parts[: -len(chain)]), ".".join(chain), distinctive
    return None


def trace_client(root: str, mod: TsModule, modules: dict[str, TsModule]
                 ) -> tuple[Fact, tuple[TsModule, Node] | None] | None:
    if root in mod.clients:
        provider, new = mod.clients[root]
        return Fact(value=provider, status="observed", cite=[cite(mod.path, new)]), (mod, new)
    if root.startswith("this."):
        for name, (provider, new) in mod.clients.items():
            if name.split(".")[-1] == root.split(".")[-1]:
                return (Fact(value=provider, status="observed", cite=[cite(mod.path, new)]),
                        (mod, new))
    head = root.split(".")[0]
    imp = mod.imports.get(head)
    if imp is not None:
        other = resolve_module(mod, imp[0], modules)
        if other is not None and imp[1] in other.clients:
            provider, new = other.clients[imp[1]]
            return (Fact(value=provider, status="observed", cite=[cite(other.path, new)]),
                    (other, new))
        if imp[0] in SDKS:
            return (Fact(value=SDKS[imp[0]], status="observed", cite=[f"{mod.path}:{imp[2]}"]),
                    None)
    sdks = mod.sdk_imports()
    if len(sdks) == 1:
        provider, ln = next(iter(sdks.items()))
        return (Fact(value=provider, status="inferred", cite=[f"{mod.path}:{ln}"],
                     note=f"`{root}` is not traced to a client; this file imports one SDK"), None)
    return None


def find_calls(mod: TsModule, modules: dict[str, TsModule], repo_sdks: set[str]) -> list[TsFound]:
    out: list[TsFound] = []
    for n in nodes(mod.root):
        if n.type != "call_expression":
            continue
        hit = match(mod, n)
        if hit is None:
            continue
        root, api, distinctive = hit
        func = named_function(n)
        if api in AI_FUNCTIONS:
            model = props(first_object(n)).get("model")
            got = ai_provider(model, mod, modules) if model is not None else None
            if got is not None:
                provider, ln = got
                out.append(TsFound(mod, n, func, api, Fact(value=provider, status="observed",
                                                           cite=[f"{mod.path}:{ln}"])))
            elif model is not None and string_value(model) and "/" in string_value(model):  # type: ignore[operator]
                out.append(TsFound(mod, n, func, api, Fact(
                    value="Vercel AI Gateway", status="inferred", cite=[cite(mod.path, model)],
                    note="a 'provider/model' string is routed by the AI SDK's gateway")))
            else:
                out.append(TsFound(mod, n, func, api, None, why=(
                    "the model for this AI SDK call is not a provider function from a known "
                    "package, so its provider cannot be read here")))
            continue
        if root.split(".")[0] in enclosing_params(n):
            owner = fname(func) or "an anonymous function"
            out.append(TsFound(mod, n, func, api, None, why=(
                f"the client comes from parameter `{root.split('.')[0]}` of {owner}, so its "
                "provider and settings cannot be read here; whoever calls it decides")))
            continue
        traced = trace_client(root, mod, modules)
        if traced is not None:
            provider, client = traced
            out.append(TsFound(mod, n, func, api, provider, client=client))
        elif distinctive or repo_sdks & {"Anthropic", "Mistral", "OpenAI"}:
            out.append(TsFound(mod, n, func, api, None, why=(
                f"`{root}` is not traced to a client from a known SDK, so the provider is "
                "unknown; reading where it is created would settle it")))
    return out


# --- facts for one call --------------------------------------------------------------------

def retry_fact(f: TsFound, frame: TsFrame, after: TsAfter, here: str) -> Fact:
    texts: list[str] = []
    cites: list[str] = []
    for w in after.wrappers:
        fn = w.child_by_field_name("function")
        name = dotted(fn) if fn is not None else None
        if name and re.search(r"retry|backoff", name, re.I):
            texts.append(f"wrapped in {name}")
            cites.append(f"{frame.mod.path}:{line(w)}")
    if f.client is not None:
        mod, new = f.client
        args = new.child_by_field_name("arguments")
        opts = props(unwrap(args.named_children[0])) if args is not None and args.named_children \
            else {}
        if "maxRetries" in opts:
            texts.append(f"client maxRetries: {txt(opts['maxRetries'])}")
            cites.append(cite(mod.path, opts["maxRetries"]))
    if frame.func is not None:
        for n in nodes(frame.func):
            if n.type in ("for_statement", "for_in_statement", "while_statement",
                          "do_statement") and n.start_byte <= f.call.start_byte < n.end_byte:
                texts.append(f"called inside a loop at line {line(n)}")
                cites.append(cite(frame.mod.path, n))
                break
    if texts:
        return Fact(value="; ".join(texts), status="observed", cite=cites)
    return Fact(value="none in this function", status="unknown", cite=[here],
                note="the SDK client may retry by default, and callers are not checked")


def call_site(f: TsFound, frame: TsFrame, modules: dict[str, TsModule]) -> CallSite:
    path = f.mod.path
    here = f"{path}:{line(f.call)}"
    obj = props(first_object(f.call))
    model = model_fact(obj.get("model"), frame, here, modules)
    p = prompt_fact(obj, frame, modules)
    prompt = Fact(value="; ".join(p.parts), status=p.status,  # type: ignore[arg-type]
                  cite=list(dict.fromkeys(p.cites)))
    inputs = Fact(value="; ".join(dict.fromkeys(p.inputs)) or "none: the prompt is fixed",
                  status="observed" if p.inputs or p.status == "observed" else "inferred",
                  cite=list(dict.fromkeys(p.input_cites)),
                  note=("loaded at runtime: " + "; ".join(p.loaded)) if p.loaded else None)
    fmt = Fact(value="not set: free text", status="observed", cite=[here])
    for key in FORMAT_KEYS:
        if key in obj:
            value = obj[key]
            fmt = Fact(value=short(value) if key == "response_format" else f"{key}: {short(value)}",
                       status="observed", cite=[cite(path, value)])
            break
    after = after_call(f, frame)
    order = {"parsed as JSON": 0, "returned to the caller": 2}
    steps = sorted(after.steps, key=lambda x: order.get(x, 1))
    downstream = Fact(value="; ".join(steps) or "not used after the call",
                      status="observed" if steps else "inferred", cite=after.cites or [here])
    validation = (Fact(value="; ".join(after.validation), status="observed",
                       cite=after.validation_cites) if after.validation else
                  Fact(value="none in this function", status="observed", cite=[here],
                       note="callers are not checked"))
    effects = (Fact(value="; ".join(after.effects), status="observed", cite=after.effect_cites)
               if after.effects else
               Fact(value="none in this function", status="observed", cite=[here],
                    note="callers are not checked"))
    return CallSite(path=path, line=line(f.call), function=fname(f.func), kind=f.mod.kind,
                    provider=f.provider or Fact(value="unknown", status="unknown"), api=f.api,
                    model=model, prompt=prompt, inputs=inputs, response_format=fmt,
                    downstream=downstream, validation=validation,
                    retries=retry_fact(f, frame, after, here), side_effects=effects)


def possible(f: TsFound) -> Possible:
    return Possible(path=f.mod.path, line=line(f.call), function=fname(f.func), why=f.why or "")


# --- wrappers and workloads ----------------------------------------------------------------

Link = tuple[TsModule, Node | None, Node | None]


def callers(func: Node, mod: TsModule, modules: dict[str, TsModule]
            ) -> list[tuple[Node, TsModule, Node | None]]:
    """Production calls of `func` anywhere in the repo, following imports and classes."""
    return shared_ts.calls_of(func, mod, modules)[0]


def bind(callee: Node, call: Node, caller: TsFrame) -> dict[str, tuple[Node, TsFrame]]:
    return {k: (v, caller) for k, v in shared_ts.arguments(callee, call).items()}


@dataclass
class Chain:
    """See scan.Chain."""
    links: list[Link]
    shared: int | None = None
    unsure: int = 0
    loose: bool = False


def chains(f: TsFound, modules: dict[str, TsModule]) -> list[Chain]:
    """Paths from each job down to the model call, by the same rules as scan.chains."""
    def climb(mod: TsModule, func: Node | None, prompt: list[Node], below: list[Link],
              asks: int, settled: bool, seen: set[int]) -> list[Chain]:
        size = len(below) + 1
        here = Chain([(mod, func, None), *below], size - asks if asks else None)
        if func is None or size > 5 or func.id in seen:
            return [here]
        into = shared_ts.flow(prompt, mod, func, modules)
        sure, maybe = shared_ts.calls_of(func, mod, modules)
        callers = shared_ts.above(func, mod, into, modules)
        passes = not settled and is_shared(into, callers)
        if not passes and not (fname(func) not in mod.exported and len(sure) == 1):
            if into.params and not into.own and not settled:
                here.unsure = len(maybe)
                here.loose = any(c.loose for c in callers) or (
                    not sure and shared_ts.handed_around(func, modules))
            return [here]
        found = [c for call, cmod, cfunc in sure for c in climb(
            cmod, cfunc, shared_ts.passed(func, call, into), [(mod, func, call), *below],
            size if passes else asks, not passes and (settled or into.own), seen | {func.id})]
        if passes and any(c.loose for c in found):
            here.loose = True
            return [*(c for c in found if not c.loose), here]
        return found

    values = [v for k, v in props(first_object(f.call)).items() if k in PROMPT_KEYS]
    return climb(f.mod, f.func, values, [], 0, False, set())


def frames(chain: list[Link]) -> TsFrame:
    outer: TsFrame | None = None
    for mod, func, call in chain:
        if outer is None or call is None or func is None:
            outer = TsFrame(mod, func)
            continue
        outer.upto = call.start_byte
        outer = TsFrame(mod, func, bindings=bind(func, call, outer), caller=(call, outer))
    assert outer is not None
    return outer


def kebab(name: str) -> str:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "-", name).replace("_", "-").strip("-").lower()


@dataclass
class TsEntry:
    workload: Workload
    found: TsFound
    path: Chain

    @property
    def chain(self) -> list[Link]:
        return self.path.links

    @property
    def asked(self) -> Node:
        """The call that holds the prompt: the one into a shared function, or the model call."""
        i = self.path.shared
        link = self.path.links[i][2] if i is not None else None
        return link if link is not None else self.found.call

    @property
    def site(self) -> tuple[str, int]:
        i = self.path.shared
        return (self.path.links[i - 1][0] if i else self.found.mod).path, line(self.asked)


@dataclass
class TsScan:
    modules: dict[str, TsModule]
    found: list[TsFound]
    entries: list[TsEntry]
    fallbacks: dict[int, list[TsFound]]
    notes: list[str]


def scan(root: Path, files: list[str],
         evidence: Callable[[str, dict[str, TsModule]], list[Fact]]) -> TsScan:
    """`evidence(entry, modules)` is supplied by the caller, over every language's tests."""
    modules: dict[str, TsModule] = {}
    notes: list[str] = []
    for rel in files:
        mod = load(root, rel)
        modules[rel] = mod
        if mod.partial:
            notes.append(f"{rel} has syntax the parser could not read; facts from it may be "
                         "incomplete")
    repo_sdks = {p for m in modules.values() for p in m.sdk_imports()}
    found = [f for m in modules.values() for f in find_calls(m, modules, repo_sdks)]
    backups = fallbacks(found)
    skip = {b.call.id for bs in backups.values() for b in bs}
    entries: list[TsEntry] = []
    for f in found:
        if f.mod.kind != "production" or f.provider is None or f.call.id in skip:
            continue
        for path in chains(f, modules):
            chain, i = path.links, path.shared
            mod, func, _ = chain[0]
            entry = fname(func) or "(module level)"
            site = call_site(f, frames(chain), modules)
            entries.append(TsEntry(Workload(
                name=kebab(entry) if func is not None else PurePosixPath(mod.path).stem,
                entry=entry, path=mod.path,
                line=line(func) if func is not None else line(f.call), call=site,
                via=[fname(fn) or "?" for _, fn, _ in chain[1:] if fn is not None],
                asked=f"{chain[i - 1][0].path}:{line(chain[i][2])}" if i else None,  # type: ignore[arg-type]
                passes_on=path.loose or path.unsure > 0, maybe_used=path.unsure,
                evidence=evidence(entry, modules)), f, path))
    return TsScan(modules, found, one_each(entries), backups, notes)


def one_each(entries: list[TsEntry]) -> list[TsEntry]:
    """One entry per job, however many providers its shared function can reach."""
    jobs: dict[int, list[TsEntry]] = {}
    for e in entries:
        jobs.setdefault(e.asked.id, []).append(e)
    for first, *rest in jobs.values():
        first.workload = reaches(first.workload, [e.workload for e in rest])
    return [same[0] for same in jobs.values()]


def fallbacks(found: list[TsFound]) -> dict[int, list[TsFound]]:
    out: dict[int, list[TsFound]] = {}
    for f in found:
        for t in nodes(f.mod.root):
            if t.type != "try_statement":
                continue
            body, handler = t.child_by_field_name("body"), t.child_by_field_name("handler")
            if body is None or handler is None:
                continue
            if not body.start_byte <= f.call.start_byte < body.end_byte:
                continue
            backup = [b for b in found if b.mod is f.mod
                      and handler.start_byte <= b.call.start_byte < handler.end_byte]
            if backup:
                out.setdefault(f.call.id, []).extend(backup)
    return out
