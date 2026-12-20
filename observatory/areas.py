"""Repo map: split a project into code areas, and map touched paths onto them.

Areas are the "where" of the routing map. They come from the repository's own
structure (the first `depth` directory levels) unless the developer defines
them in trial.yaml (`areas.define`, first match wins).

The code supplies the map and the risk *suggestions*, never verdicts. Risk is
applied only when the developer writes it into trial.yaml.

Paths from past sessions may no longer exist, so classification is by path
pattern, not by what's on disk today.
"""

from __future__ import annotations

import os
import re
import subprocess
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

ROOT = "(root)"
OUTSIDE = "(outside repo)"
UNKNOWN = "(unknown)"

SKIP_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        ".venv",
        "venv",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".tox",
        "dist",
        "build",
        ".next",
        "target",
    }
)

LANGUAGES = {
    ".py": "Python",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".go": "Go",
    ".rs": "Rust",
    ".java": "Java",
    ".kt": "Kotlin",
    ".rb": "Ruby",
    ".php": "PHP",
    ".cs": "C#",
    ".swift": "Swift",
    ".c": "C",
    ".h": "C",
    ".cpp": "C++",
    ".sql": "SQL",
    ".sh": "Shell",
    ".tf": "Terraform",
    ".md": "Markdown",
    ".html": "HTML",
    ".css": "CSS",
    ".yaml": "YAML",
    ".yml": "YAML",
    ".json": "JSON",
    ".toml": "TOML",
}

NON_CODE = frozenset({"Markdown", "HTML", "CSS", "YAML", "JSON", "TOML"})
CODE_LANGUAGES = frozenset(LANGUAGES.values()) - NON_CODE

TEST_DIRS = frozenset({"tests", "test", "__tests__", "spec"})
# Module names too common to say which code a test covers.
GENERIC_STEMS = frozenset(
    {"__init__", "index", "main", "utils", "util", "helpers", "common", "conftest", "setup",
     "test", "tests", "app", "base", "types", "config"}
)
_TEST_FILE = re.compile(r"^test_.*\.py$|.*_test\.(py|go)$|.*\.(test|spec)\.[jt]sx?$")
_RISK_DIR = re.compile(
    r"^(auth|authn|authz|login|oauth|billing|payments?|invoices?|migrations?|infra|"
    r"infrastructure|terraform|deploy|security|crypto|secrets?|permissions?)$",
    re.IGNORECASE,
)


class AreaDef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    paths: list[str] = Field(min_length=1)
    risk: Literal["high"] | None = None


class MinEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    turns: int = 30
    sessions: int = 5


class AreasConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    root: str = "."
    depth: int = Field(default=1, ge=1)
    define: list[AreaDef] = []
    min_evidence: MinEvidence = MinEvidence()


def _glob_regex(pattern: str) -> re.Pattern[str]:
    out, i = [], 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("/**", i) and i + 3 == len(pattern):
            out.append("(?:/.*)?")  # "dir/**" also matches "dir" itself
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def glob_match(path: str, pattern: str) -> bool:
    """Repo-relative glob match where `*` stays within a folder and `**` crosses them."""
    return _glob_regex(pattern).match(path) is not None


def _is_git_worktree(root: Path) -> bool:
    try:
        r = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--is-inside-work-tree"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0 and r.stdout.strip() == "true"


def list_repo_files(root: Path) -> list[str]:
    """Repo-relative files, sorted. Uses git (respects .gitignore) when it can."""
    if _is_git_worktree(root):
        r = subprocess.run(
            ["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard"],
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        )
        return sorted(line for line in r.stdout.splitlines() if line)
    files: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        rel_dir = os.path.relpath(dirpath, root)
        for name in filenames:
            files.append(name if rel_dir == "." else f"{rel_dir}/{name}".replace(os.sep, "/"))
    return sorted(files)


def is_test_file(rel: str) -> bool:
    parts = rel.split("/")
    return bool(_TEST_FILE.match(parts[-1])) or any(p in TEST_DIRS for p in parts[:-1])


@dataclass
class AreaInfo:
    name: str
    source: Literal["auto", "defined"]
    files: int = 0
    languages: list[str] = field(default_factory=list)
    has_tests: bool = False
    risk: Literal["high"] | None = None


@dataclass
class RepoMap:
    root: Path
    config: AreasConfig
    files: list[str]
    dirs: set[str]
    areas: dict[str, AreaInfo] = field(default_factory=dict)
    suggestions: list[AreaDef] = field(default_factory=list)

    def _relative(self, path: str) -> str | None:
        """Repo-relative path, '' for the root, None if outside the repo."""
        if not os.path.isabs(path):
            rel = os.path.normpath(path).replace(os.sep, "/")
            return None if rel.startswith("..") else ("" if rel == "." else rel)
        norm = os.path.normpath(path)
        for base in {str(self.root), os.path.realpath(self.root)}:
            rel = os.path.relpath(norm, base)
            if not rel.startswith(".."):
                return "" if rel == "." else rel.replace(os.sep, "/")
        return None

    def area_of(self, path: str | None) -> str:
        """The area a path belongs to: a name, ROOT, OUTSIDE or UNKNOWN."""
        if not path:
            return UNKNOWN
        rel = self._relative(path)
        if rel is None:
            return OUTSIDE
        if rel == "":
            return ROOT
        for d in self.config.define:
            if any(glob_match(rel, p) for p in d.paths):
                return d.name
        is_dir = rel in self.dirs or (self.root / rel).is_dir()
        parts = rel.split("/") if is_dir else rel.split("/")[:-1]
        area = "/".join(parts[: self.config.depth])
        if not area:
            return ROOT
        # Only folders the repo actually has (git refs, .git, ignored output don't count).
        return area if area in self.dirs else UNKNOWN


def _token_names(rel: str) -> set[str]:
    """Names a test file can refer to: its folders, its words, and its stem
    without the test marker (test_openai_compat.py -> "openai_compat")."""
    parts = rel.split("/")
    names = {p.lower() for p in parts[:-1] if p not in TEST_DIRS}
    stem = parts[-1].split(".")[0].lower()
    words = [t for t in re.split(r"[_\-]", stem) if t and t not in ("test", "spec")]
    names |= set(words)
    # every run of consecutive words: test_import_claude_code -> "claude_code", ...
    for i in range(len(words)):
        for j in range(i + 2, len(words) + 1):
            names.add("_".join(words[i:j]))
    return names


def build_repo_map(root: Path, config: AreasConfig | None = None) -> RepoMap:
    config = config or AreasConfig()
    root = root.absolute()
    files = list_repo_files(root)
    dirs = {"/".join(f.split("/")[:i]) for f in files for i in range(1, f.count("/") + 1)}
    m = RepoMap(root=root, config=config, files=files, dirs=dirs)
    defined = {d.name: d for d in config.define}

    langs: dict[str, Counter[str]] = {}
    test_files: list[str] = []
    for f in files:
        name = m.area_of(f)
        info = m.areas.get(name)
        if info is None:
            d = defined.get(name)
            info = AreaInfo(
                name=name,
                source="defined" if d else "auto",
                risk=d.risk if d else None,
            )
            m.areas[name] = info
        info.files += 1
        lang = LANGUAGES.get(os.path.splitext(f)[1].lower())
        if lang:
            langs.setdefault(name, Counter())[lang] += 1
        if is_test_file(f):
            test_files.append(f)
            info.has_tests = True

    stems: dict[str, set[str]] = {}
    for f in files:
        stem = f.split("/")[-1].split(".")[0].lower()
        is_code = LANGUAGES.get(os.path.splitext(f)[1].lower()) in CODE_LANGUAGES
        if is_code and len(stem) >= 3 and stem not in GENERIC_STEMS and not is_test_file(f):
            stems.setdefault(m.area_of(f), set()).add(stem)

    for name, info in m.areas.items():
        info.languages = [lang for lang, _ in langs.get(name, Counter()).most_common(3)]
        if info.has_tests or name == ROOT:
            continue
        # A test elsewhere covers this area if it names the area (tests/test_api.py
        # -> api/) or one of its modules (tests/test_cli.py -> pkg/cli.py).
        keys = {name.split("/")[-1].lower()} | stems.get(name, set())
        info.has_tests = any(
            m.area_of(t) != name and keys & _token_names(t) for t in test_files
        )

    m.suggestions = _suggest_risk(m)
    return m


def _suggest_risk(m: RepoMap) -> list[AreaDef]:
    out: list[AreaDef] = []
    taken: set[str] = set()
    for d in sorted(m.dirs, key=lambda x: (x.count("/"), x)):
        if not _RISK_DIR.match(d.split("/")[-1]):
            continue
        if any(d == s or d.startswith(s + "/") for s in taken):
            continue  # an outer folder is already suggested
        inside = [f for f in m.files if f.startswith(d + "/")]
        if inside and all(m.areas[m.area_of(f)].risk == "high" for f in inside):
            continue  # the developer already flagged it
        name = d.split("/")[-1]
        if any(s.name == name for s in out):
            name = d.replace("/", "-")
        out.append(AreaDef(name=name, paths=[f"{d}/**"], risk="high"))
        taken.add(d)
    return out


def suggestions_yaml(suggestions: list[AreaDef]) -> str:
    """A ready-to-paste `areas.define` block."""
    block = {"areas": {"define": [s.model_dump() for s in suggestions]}}
    return yaml.safe_dump(block, sort_keys=False)
