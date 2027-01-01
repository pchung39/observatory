"""Copy the request a call really sends: its prompt, settings and how the answer is read.

Everything is read from the source, and prompt files inside the project; nothing is imported
or run. Inputs become {placeholders}. Whatever cannot be read exactly is named in
`not_copied` and left out: a prompt is either the app's own or it is not claimed to be.
"""

import ast
import dataclasses
import re
import string
import textwrap
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from observatory.contracts import Parsing
from observatory.contracts.tools import UnknownTool, shared_choice, shared_tool
from observatory.discovery.python import (
    VALIDATORS,
    Frame,
    Module,
    dotted,
    module_const,
    resolve_const,
    resolve_function,
    tool_arguments,
    unparse,
)

PORTABLE = ("temperature", "top_p", "response_format")  # settings that mean the same everywhere
TOOL_SETTINGS = ("tool_choice", "parallel_tool_calls")
LIMITS = ("max_tokens", "max_completion_tokens", "max_output_tokens")
PROMPTS = ("system", "instructions", "messages", "input", "prompt", "contents")
HANDLED = {*PORTABLE, *LIMITS, *PROMPTS, "model", "stream", "stream_options", "timeout", "tools",
           "functions", "metadata", "user"}  # not settings of the answer, or refused elsewhere
TEXT_CALLS = {"removeprefix", "removesuffix", "strip", "lstrip", "rstrip", "replace", "split",
              "startswith", "endswith", "sub", "search", "match", "findall", "fullmatch",
              "compile", "partition"}
MAX_PROMPT = 200_000


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    copied: bool  # the whole prompt was read exactly
    system: str | None = None
    fill_system: bool = False  # the system prompt has {placeholders} too
    user: str | None = None
    prefill: str | None = None
    inputs: list[str] = Field(default_factory=list)
    settings: dict[str, Any] = Field(default_factory=dict)
    max_tokens: int | None = None
    tools: list[dict[str, Any]] | None = None  # in one shape, whichever API the app uses
    tools_unread: str | None = None  # why the tools it gives the model could not be copied
    json_output: bool = False  # the app reads the answer as JSON
    parsing: Parsing = Parsing()
    files: list[str] = Field(default_factory=list)  # where the prompt's text was read
    not_copied: list[str] = Field(default_factory=list)


class Unreadable(Exception):
    pass


class UnreadableFile(Unreadable):
    """A prompt file: fixed text we could not read, so never treated as an input."""


def _esc(text: str) -> str:
    return text.replace("{", "{{").replace("}", "}}")


def _plain(text: str) -> str:
    return text.replace("{{", "{").replace("}}", "}")


class _Reader:
    def __init__(self, root: Path, modules: dict[str, Module]) -> None:
        self.root, self.modules = root.resolve(), modules
        self.files: list[str] = []
        self.keep_files = False  # note where constants are read, as text() always does
        self.names: dict[str, str] = {}  # placeholder -> the expression it stands for

    # names ------------------------------------------------------------------------------------

    def _assigned(self, name: str, frame: Frame) -> ast.expr | None:
        """The one value a local name can have. More than one possible value is unreadable."""
        if frame.func is None:
            return None
        values, changed = [], False
        for n in ast.walk(frame.func):
            if getattr(n, "lineno", 0) >= frame.upto:
                continue
            if isinstance(n, ast.Assign) and any(
                    isinstance(t, ast.Name) and t.id == name for t in n.targets):
                values.append(n.value)
            elif isinstance(n, ast.AugAssign) and dotted(n.target) == name:
                changed = True
            elif (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                  and dotted(n.func.value) == name
                  and n.func.attr in ("append", "extend", "insert")):
                changed = True
        if changed or len(values) > 1:
            raise Unreadable(f"`{name}` changes before the call")
        return values[0] if values else None

    def _follow(self, node: ast.expr, frame: Frame) -> tuple[ast.expr, Frame] | None:
        """What a name stands for, one step back; None when it is an input."""
        if isinstance(node, ast.Attribute):
            hit = module_const(node, frame.mod, self.modules)
            return (hit[1].value, Frame(hit[0], None)) if hit else None
        if not isinstance(node, ast.Name):
            return None
        local = self._assigned(node.id, frame)
        is_param = any(p.arg == node.id for p in frame.params)
        if local is not None:
            if is_param:
                raise Unreadable(f"`{node.id}` changes before the call")
            return local, frame
        if node.id in frame.bindings:
            return frame.bindings[node.id]
        if is_param:
            default = frame.default(node.id) if frame.caller is not None else None
            return (default, frame) if default is not None else None
        hit = resolve_const(node.id, frame.mod, self.modules)
        return (hit[1].value, Frame(hit[0], None)) if hit else None

    # values -----------------------------------------------------------------------------------

    def literal(self, node: ast.expr, frame: Frame, depth: int = 0) -> Any:
        """A constant value: a number, text, list or dict, followed through names."""
        if depth > 12:
            raise Unreadable(unparse(node, 40))
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            value = self.literal(node.operand, frame, depth + 1)
            if isinstance(value, (int, float)):
                return -value
        if (self.keep_files and isinstance(node, (ast.List, ast.Dict))
                and frame.mod.path not in self.files):
            self.files.append(frame.mod.path)
        if isinstance(node, ast.List):
            return [self.literal(x, frame, depth + 1) for x in node.elts]
        if isinstance(node, ast.Tuple):
            return tuple(self.literal(x, frame, depth + 1) for x in node.elts)
        if isinstance(node, ast.Dict) and None not in node.keys:
            return {self.literal(k, frame, depth + 1): self.literal(v, frame, depth + 1)
                    for k, v in zip(node.keys, node.values, strict=True) if k is not None}
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and not node.args
                and node.func.attr == "model_json_schema" and not node.keywords):
            return self.schema(node.func.value, frame.mod)
        nxt = self._follow(node, frame)
        if nxt is None:
            raise Unreadable(unparse(node, 40))
        return self.literal(*nxt, depth + 1)

    def tools(self, node: ast.expr, frame: Frame) -> list[dict[str, Any]] | None:
        """The tools the app gives the model. A list that anything adds to is unreadable."""
        at: tuple[ast.expr, Frame] | None = (node, frame)
        while at is not None and isinstance(at[0], (ast.Name, ast.Attribute)):
            node, frame = at
            at = self._follow(node, frame)
            name = (dotted(node) or "").rpartition(".")[2]
            if at is not None and at[1].func is None and _grows(name, at[1].mod.tree):
                raise Unreadable(f"`{name}` changes while the app runs")
        if at is not None:
            node, frame = at
        self.keep_files = True
        try:
            found = self.literal(node, frame)
        finally:
            self.keep_files = False
        if not found:
            return None
        if not isinstance(found, (list, tuple)):
            raise Unreadable(f"`{unparse(node, 40)}`")
        try:
            return [shared_tool(t) for t in found]
        except UnknownTool as e:
            raise Unreadable(str(e)) from e

    def schema(self, node: ast.expr, mod: Module) -> dict[str, Any]:
        """The JSON schema pydantic makes for a flat model of plain types. Anything else
        (nested models, validators, config, constraints) is unreadable, not approximated."""
        name = dotted(node) or ""
        source, _, last = mod.imports.get(name, ("", 0))[0].rpartition(".")
        where = self.modules.get(source) or mod
        cls = next((n for n in where.tree.body if isinstance(n, ast.ClassDef)
                    and n.name == (last or name)), None)
        if cls is None or [dotted(b) for b in cls.bases] not in (["BaseModel"],
                                                                 ["pydantic.BaseModel"]):
            raise Unreadable(f"the schema of {name}")
        frame, props, required = Frame(where, None), {}, []
        out: dict[str, Any] = {}
        for i, s in enumerate(cls.body):
            if i == 0 and isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant):
                out["description"] = ast.get_docstring(cls)
                continue
            if isinstance(s, ast.Pass):
                continue
            if not (isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name)):
                raise Unreadable(f"the schema of {name}")
            field = s.target.id
            prop = _type_schema(s.annotation)
            value, extra = s.value, {}
            if isinstance(value, ast.Call) and dotted(value.func) == "Field":
                extra = {k.arg: k.value for k in value.keywords}
                value = value.args[0] if value.args else extra.pop("default", None)
                if isinstance(value, ast.Constant) and value.value is ...:
                    value = None
                if set(extra) - {"description"}:
                    raise Unreadable(f"the schema of {name}")
            if value is None:
                required.append(field)
            else:
                prop["default"] = self.literal(value, frame)
            if "description" in extra:
                prop["description"] = self.literal(extra["description"], frame)
            props[field] = prop | {"title": field.replace("_", " ").title()}
        return out | {"properties": props, "title": cls.name, "type": "object"} | (
            {"required": required} if required else {})

    def path(self, node: ast.expr, frame: Frame, depth: int = 0) -> Path:
        """A file path built from __file__ and constants. A bare one is relative to the repo."""
        if depth > 12:
            raise UnreadableFile("the path of a prompt file")
        if isinstance(node, ast.Name) and node.id == "__file__":
            return self.root / frame.mod.path
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return Path(node.value)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            return self.path(node.left, frame, depth + 1) / self.path(node.right, frame, depth + 1)
        if isinstance(node, ast.Attribute) and node.attr == "parent":
            return self.path(node.value, frame, depth + 1).parent
        if (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute)
                and node.value.attr == "parents"):
            up = self.literal(node.slice, frame)
            return self.path(node.value.value, frame, depth + 1).parents[up]
        if isinstance(node, ast.Call):
            name = dotted(node.func) or ""
            last = node.func.attr if isinstance(node.func, ast.Attribute) else name
            args = [self.path(a, frame, depth + 1) for a in node.args]
            if last in ("Path", "abspath", "realpath") and len(args) == 1:
                return args[0]
            if last == "dirname" and len(args) == 1:
                return args[0].parent
            if name.endswith("path.join") and args:
                return args[0].joinpath(*args[1:])
            if isinstance(node.func, ast.Attribute) and last in ("resolve", "absolute"):
                return self.path(node.func.value, frame, depth + 1)
            if isinstance(node.func, ast.Attribute) and last == "joinpath":
                return self.path(node.func.value, frame, depth + 1).joinpath(*args)
        nxt = self._follow(node, frame)
        if nxt is None:
            raise UnreadableFile("the path of a prompt file")
        return self.path(*nxt, depth + 1)

    def _file(self, node: ast.expr, frame: Frame) -> str:
        path = (self.root / self.path(node, frame)).resolve()
        if not path.is_relative_to(self.root):
            raise UnreadableFile("a prompt file outside the project")
        if path.name.startswith(".env") or not path.is_file():
            raise UnreadableFile("a prompt file that is not there")
        if path.stat().st_size > MAX_PROMPT:
            raise UnreadableFile("a very large prompt file")
        rel = str(path.relative_to(self.root))
        if rel not in self.files:
            self.files.append(rel)
        try:
            return path.read_text(encoding="utf-8")
        except UnicodeDecodeError as e:
            raise UnreadableFile("a prompt file that is not text") from e

    # text: a template whose literal braces are doubled --------------------------------------------

    def text(self, node: ast.expr, frame: Frame, depth: int = 0) -> str:
        if depth > 20:
            raise Unreadable(unparse(node, 40))
        if isinstance(node, ast.Constant):
            if isinstance(node.value, str):
                if frame.mod.path not in self.files:
                    self.files.append(frame.mod.path)
                return _esc(node.value)
            raise Unreadable(unparse(node, 40))
        if isinstance(node, ast.JoinedStr):
            return "".join(self.text(v, frame, depth + 1) if isinstance(v, ast.Constant)
                           else self.piece(v, frame, depth + 1) for v in node.values)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return self.piece(node.left, frame, depth + 1) + self.piece(node.right, frame,
                                                                       depth + 1)
        if isinstance(node, ast.List):  # content blocks: [{"type": "text", "text": …}]
            return "\n\n".join(self._block(b, frame, depth + 1) for b in node.elts)
        if isinstance(node, ast.Call):
            return self._text_call(node, frame, depth)
        nxt = self._follow(node, frame)
        if nxt is not None:
            return self.text(*nxt, depth + 1)
        if isinstance(node, ast.Name) and any(p.arg == node.id for p in frame.params):
            return self._placeholder(node)
        raise Unreadable(f"`{unparse(node, 40)}`")

    def _block(self, node: ast.expr, frame: Frame, depth: int) -> str:
        fields = _fields(node)
        kind = fields.get("type")
        if "text" not in fields or not (kind is None or isinstance(kind, ast.Constant)
                                        and kind.value in ("text", "input_text")):
            raise Unreadable("content that is not text")
        return self.text(fields["text"], frame, depth)

    def _text_call(self, node: ast.Call, frame: Frame, depth: int) -> str:
        func = node.func
        if isinstance(func, ast.Attribute):
            if func.attr == "read_text":
                return _esc(self._file(func.value, frame))
            if (func.attr == "read" and isinstance(func.value, ast.Call)
                    and dotted(func.value.func) == "open" and func.value.args):
                return _esc(self._file(func.value.args[0], frame))
            if func.attr in ("strip", "lstrip", "rstrip") and not node.args:
                return getattr(self.text(func.value, frame, depth + 1), func.attr)()
            if func.attr == "format" and not any(kw.arg is None for kw in node.keywords):
                return self._format(node, func.value, frame, depth)
            if func.attr == "replace" and len(node.args) == 2:
                old = self.text(node.args[0], frame, depth + 1)
                return self.text(func.value, frame, depth + 1).replace(
                    old, self.piece(node.args[1], frame, depth + 1))
            if dotted(func) == "textwrap.dedent" and len(node.args) == 1:
                return textwrap.dedent(self.text(node.args[0], frame, depth + 1))
        raise Unreadable(f"`{unparse(node, 40)}`")

    def _format(self, node: ast.Call, base: ast.expr, frame: Frame, depth: int) -> str:
        template = _plain(self.text(base, frame, depth + 1))
        given = {kw.arg: kw.value for kw in node.keywords}
        given |= {str(i): a for i, a in enumerate(node.args)}
        out, auto = [], 0
        try:
            for lit, name, spec, conv in string.Formatter().parse(template):
                out.append(_esc(lit))
                if name is None:
                    continue
                if name == "":
                    name, auto = str(auto), auto + 1
                if name not in given or spec or conv:
                    raise Unreadable(f"the template field {{{name}}}")
                out.append(self.piece(given[name], frame, depth + 1))
        except ValueError as e:
            raise Unreadable("a template that does not parse") from e
        return "".join(out)

    def piece(self, node: ast.expr, frame: Frame, depth: int) -> str:
        """Part of a message: its fixed text if it has any, else a placeholder for the input."""
        plain = node
        if isinstance(node, ast.FormattedValue):
            plain = node.value
            if node.conversion != -1 or node.format_spec is not None:
                return self._placeholder(plain)
        try:
            return self.text(plain, frame, depth + 1)
        except UnreadableFile:
            raise
        except Unreadable:
            pass
        try:
            return _esc(str(self.literal(plain, frame)))
        except Unreadable:
            return self._placeholder(plain)

    def _placeholder(self, node: ast.expr) -> str:
        source = ast.unparse(node)
        name = re.sub(r"\W+", "_", source).strip("_").lower()[:40] or "value"
        if name[0].isdigit():
            name = f"value_{name}"
        base, i = name, 2
        while self.names.get(name, source) != source:
            name, i = f"{base}_{i}", i + 1
        self.names[name] = source
        return "{" + name + "}"


def _type_schema(node: ast.expr) -> dict[str, Any]:
    names = {"str": "string", "int": "integer", "float": "number", "bool": "boolean"}
    if isinstance(node, ast.Name) and node.id in names:
        return {"type": names[node.id]}
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr) and isinstance(
            node.right, ast.Constant) and node.right.value is None:
        return {"anyOf": [_type_schema(node.left), {"type": "null"}]}
    if isinstance(node, ast.Subscript):
        kind = (dotted(node.value) or "").rpartition(".")[2]
        if kind == "Optional":
            return {"anyOf": [_type_schema(node.slice), {"type": "null"}]}
        if kind in ("list", "List"):
            return {"items": _type_schema(node.slice), "type": "array"}
        values = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        if kind == "Literal" and len(values) > 1 and all(
                isinstance(v, ast.Constant) and isinstance(v.value, str) for v in values):
            return {"enum": [v.value for v in values], "type": "string"}
    raise Unreadable(f"the type {unparse(node, 40)}")


def _fields(node: ast.expr) -> dict[str, ast.expr]:
    if not isinstance(node, ast.Dict):
        return {}
    return {k.value: v for k, v in zip(node.keys, node.values, strict=True)
            if isinstance(k, ast.Constant) and isinstance(k.value, str)}


def _messages(r: _Reader, node: ast.expr, frame: Frame, turns: bool) -> list[tuple[str, str]]:
    """(role, text) for each message. `turns` is true when it can only be a list of messages."""
    for _ in range(12):
        if isinstance(node, (ast.List, ast.BinOp)):
            break
        nxt = r._follow(node, frame)
        if nxt is None:
            break
        node, frame = nxt
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add) and (
            turns or any(isinstance(x, ast.List) for x in (node.left, node.right))):
        return [*_messages(r, node.left, frame, True), *_messages(r, node.right, frame, True)]
    if not isinstance(node, ast.List):
        if turns:
            raise Unreadable(f"`{unparse(node, 30)}` is not written out in the code")
        return [("user", r.text(node, frame))]  # input="text", contents="text"
    out = []
    for m in node.elts:
        if isinstance(m, ast.Starred):  # [{"role": "system", …}, *messages]
            out += _messages(r, m.value, frame, True)
            continue
        fields = _fields(m)
        if "role" not in fields or "content" not in fields:
            raise Unreadable("a message that is not written out in the code")
        out.append((str(r.literal(fields["role"], frame)), r.text(fields["content"], frame)))
    return out


def _spread(r: _Reader, node: ast.expr, frame: Frame) -> dict[str, tuple[ast.expr, Frame]]:
    """The settings in `**kwargs`: a dict filled in the function, with ifs on known values."""
    if not isinstance(node, ast.Name) or frame.func is None:
        raise Unreadable(f"the settings in **{unparse(node, 30)}")
    name = node.id
    refuse = Unreadable(f"the settings in **{name}")
    out: dict[str, tuple[ast.expr, Frame]] = {}
    seen = False

    def visit(body: list[ast.stmt]) -> None:
        nonlocal seen
        for s in body:
            if s.lineno >= frame.upto or name not in {
                    n.id for n in ast.walk(s) if isinstance(n, ast.Name)}:
                continue
            target = s.targets[0] if isinstance(s, ast.Assign) and len(s.targets) == 1 else None
            if isinstance(target, ast.Name) and target.id == name and isinstance(
                    s.value, ast.Dict) and None not in s.value.keys:
                seen = True
                out.clear()
                out.update({k: (v, frame) for k, v in _fields(s.value).items()})
            elif (isinstance(target, ast.Name) and target.id == name
                  and isinstance(s.value, ast.Call) and dotted(s.value.func) == "dict"
                  and not s.value.args and all(k.arg for k in s.value.keywords)):
                seen = True
                out.clear()
                out.update({str(k.arg): (k.value, frame) for k in s.value.keywords})
            elif (isinstance(target, ast.Subscript) and dotted(target.value) == name
                  and isinstance(target.slice, ast.Constant)):
                out[target.slice.value] = (s.value, frame)
            elif isinstance(s, ast.If):
                try:
                    visit(s.body if r.literal(s.test, frame) else s.orelse)
                except Unreadable:
                    raise refuse from None
            else:
                raise refuse

    visit(frame.func.body)
    if not seen:
        raise refuse
    return out


def _frames(frame: Frame) -> Iterator[Frame]:
    cur: Frame | None = frame
    while cur is not None:
        yield cur
        cur = cur.caller[1] if cur.caller else None


def _unused(r: _Reader, frame: Frame) -> Iterator[int]:
    """Code this call never reaches: the other side of an if on a value known here."""
    for n in ast.walk(frame.func) if frame.func is not None else ():
        if isinstance(n, (ast.If, ast.IfExp)):
            try:
                dead = n.orelse if r.literal(n.test, frame) else n.body
            except Unreadable:
                continue
            for x in dead if isinstance(dead, list) else [dead]:
                yield from (id(y) for y in ast.walk(x))


def _reading(call: ast.Call, frame: Frame, r: _Reader) -> tuple[Parsing, bool]:
    """How the app reads the answer: whether it strips a code fence, puts text back in front,
    and expects JSON. Looks at the functions around the call and the ones they call."""
    modules = r.modules
    skip = {id(n) for n in ast.walk(call)}
    scopes: list[tuple[Module, ast.AST]] = []
    for f in _frames(frame):
        if f.func is None:
            continue
        scopes.append((f.mod, f.func))
        skip.update(_unused(r, f))
        for n in ast.walk(f.func):
            if isinstance(n, ast.Call):
                hit = resolve_function(n.func, f.mod, modules)
                if hit is not None:
                    scopes.append(hit)
    fence, prepend, as_json = False, "", False
    own = {id(f.func) for f in _frames(frame)}
    for mod, scope in scopes:
        for n in ast.walk(scope):
            if id(n) in skip:
                continue
            if isinstance(n, ast.Name):
                const = resolve_const(n.id, mod, modules)
                fence |= const is not None and any(_strips_fence(x)
                                                   for x in ast.walk(const[1].value))
            if not isinstance(n, ast.Call):
                continue
            fence |= _strips_fence(n)
            if id(scope) not in own:
                continue
            name = dotted(n.func) or ""
            if name in ("json.loads", "loads") and not any(
                    tool_arguments(a) for a in n.args):
                as_json = True
                arg = n.args[0] if n.args else None
                if (isinstance(arg, ast.BinOp) and isinstance(arg.op, ast.Add)
                        and isinstance(arg.left, ast.Constant) and isinstance(arg.left.value, str)):
                    prepend = arg.left.value
            as_json |= name.rpartition(".")[2] in VALIDATORS & {
                "model_validate_json", "validate_json", "parse_raw"}
    return Parsing(code_fence=fence, prepend=prepend), as_json


def _grows(name: str, tree: ast.AST) -> bool:
    """Whether anything in the file adds to this list after it is written."""
    return any((isinstance(n, ast.AugAssign) and dotted(n.target) == name)
               or (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                   and dotted(n.func.value) == name
                   and n.func.attr in ("append", "extend", "insert"))
               for n in ast.walk(tree))


def _strips_fence(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    last = node.func.attr if isinstance(node.func, ast.Attribute) else dotted(node.func)
    return last in TEXT_CALLS and any(
        isinstance(a, ast.Constant) and isinstance(a.value, str)
        and ("```" in a.value or "`{3}" in a.value) for a in node.args)


def read_request(call: ast.Call, frame: Frame, modules: dict[str, Module], root: Path) -> Request:
    """The request `call` sends, as far as the source shows it."""
    frame = dataclasses.replace(frame, upto=call.lineno)
    r = _Reader(root, modules)
    missing: list[str] = []
    args: dict[str, tuple[ast.expr, Frame]] = {}
    for kw in call.keywords:
        if kw.arg:
            args[kw.arg] = (kw.value, frame)
            continue
        try:
            args |= _spread(r, kw.value, frame)
        except Unreadable as e:
            missing.append(str(e))

    system: list[str] = []
    user = prefill = None
    copied = True
    for name in ("system", "instructions"):
        if name in args:
            try:
                system.append(r.text(*args[name]))
            except Unreadable as e:
                copied = False
                missing.append(f"the system prompt: {e}")
    name = next((n for n in ("messages", "input", "prompt", "contents") if n in args), "")
    source = args.get(name)
    try:
        if source is None:
            raise Unreadable("no prompt in the call")
        turns = []
        for role, text in _messages(r, *source, turns=name == "messages"):
            (system if role in ("system", "developer") else turns).append(
                text if role in ("system", "developer") else (role, text))
        roles = [role for role, _ in turns]
        if roles not in (["user"], ["user", "assistant"]):
            raise Unreadable("a conversation with several turns")
        user = turns[0][1]
        prefill = _plain(turns[1][1]) if len(turns) == 2 else None
    except Unreadable as e:
        copied = False
        missing.append(f"the messages: {e}")

    settings: dict[str, Any] = {}
    max_tokens = None
    tools = tools_unread = None
    if "tools" in args or "functions" in args:
        try:
            if "tools" not in args:
                raise Unreadable("the older `functions` setting")
            tools = r.tools(*args["tools"])
        except Unreadable as e:
            tools_unread = str(e)
            missing.append(f"the tools: {e}")
    for name, (node, where) in args.items():
        try:
            if name in TOOL_SETTINGS and tools:
                value = r.literal(node, where)
                if name == "tool_choice":
                    settings |= shared_choice(value)
                elif value is not None:
                    settings[name] = value
            elif name in PORTABLE:
                value = r.literal(node, where)
                if value is not None:
                    settings[name] = value
            elif name in LIMITS:
                value = r.literal(node, where)
                max_tokens = value if isinstance(value, int) and value > 0 else max_tokens
            elif name not in HANDLED:
                missing.append(f"the setting {name}")
        except UnknownTool:
            missing.append(f"the setting {name}")
        except Unreadable:
            missing.append(f"the setting {name}, which is worked out while the app runs")

    joined = "\n\n".join(system) if system and copied else None
    fields = {n for _, n, _, _ in string.Formatter().parse(joined or "") if n}
    used = {n for _, n, _, _ in string.Formatter().parse(user or "") if n} | fields
    parsing, as_json = _reading(call, frame, r)
    return Request(
        copied=copied, system=joined if fields or joined is None else _plain(joined),
        fill_system=bool(fields), user=user, prefill=prefill,
        inputs=[n for n in r.names if n in used], settings=settings, max_tokens=max_tokens,
        tools=tools, tools_unread=tools_unread,
        json_output=as_json or "response_format" in settings, parsing=parsing,
        files=r.files, not_copied=list(dict.fromkeys(missing)))
