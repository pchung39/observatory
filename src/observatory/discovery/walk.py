"""Which files discovery may read.

Only source files are read. Dependency and build folders, version control, earlier
Observatory outputs (they hold answer keys), possible secrets and very large files are
skipped and listed, so the developer can see what was left alone. Data folders are counted,
never opened. Symlinks are not followed.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path

PYTHON = {".py"}
TYPESCRIPT = {".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs"}
SOURCE = PYTHON | TYPESCRIPT
MAX_BYTES = 1_000_000
DEPENDENCIES = {"node_modules", ".venv", "venv", "env", "site-packages", "build", "dist",
                ".tox", ".nox", ".eggs", ".next", ".nuxt", ".svelte-kit", "coverage", "out"}
QUIET = {".git", ".hg", ".svn", "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache",
         ".idea", ".vscode"}
OBSERVATORY = ".observatory"
SECRET_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".jks", ".keystore")
NOT_DATA = {".md", ".rst", ".toml", ".cfg", ".ini", ".lock", ".pyc", ".yaml", ".yml", ".map"}
# Text files that are project metadata, not data.
NOT_DATA_NAMES = ("requirements", "constraints", "license", "licence", "readme", "changelog",
                  "notice", "authors", "copying")

DEPS_REASON = "dependencies or build output"
OBS_REASON = "Observatory outputs and answer keys"
SECRET_REASON = "possible secrets"
LARGE_REASON = "over 1 MB"


def is_secret(name: str) -> bool:
    lower = name.lower()
    return (lower.startswith(".env") or lower.endswith(SECRET_SUFFIXES)
            or lower.startswith("id_rsa") or "secret" in lower or "credential" in lower)


@dataclass
class Walk:
    files: list[str] = field(default_factory=list)  # repo-relative, sorted
    skipped: dict[str, list[str]] = field(default_factory=dict)  # reason -> paths
    data: dict[str, int] = field(default_factory=dict)  # folder -> files not read


def walk(root: Path) -> Walk:
    out = Walk()

    def skip(reason: str, rel: str) -> None:
        out.skipped.setdefault(reason, []).append(rel)

    for here, dirs, names in os.walk(root, followlinks=False):
        base = Path(here)
        rel_dir = base.relative_to(root)
        keep = []
        for d in sorted(dirs):
            rel = (rel_dir / d).as_posix()
            if d in QUIET or (base / d).is_symlink():
                continue
            if d in DEPENDENCIES:
                skip(DEPS_REASON, rel)
            elif d in (OBSERVATORY, OBSERVATORY + "-demo"):
                skip(OBS_REASON, rel)
            elif d.startswith("."):
                continue
            else:
                keep.append(d)
        dirs[:] = keep
        for name in sorted(names):
            path = base / name
            rel = (rel_dir / name).as_posix()
            if path.is_symlink():
                continue
            if is_secret(name):
                skip(SECRET_REASON, rel)
                continue
            suffix = path.suffix.lower()
            if suffix in SOURCE:
                if path.stat().st_size > MAX_BYTES:
                    skip(LARGE_REASON, rel)
                else:
                    out.files.append(rel)
            elif (rel_dir.parts and suffix not in NOT_DATA
                  and not name.lower().startswith(NOT_DATA_NAMES)):
                top = rel_dir.parts[0]
                out.data[top] = out.data.get(top, 0) + 1
    out.files.sort()
    for paths in out.skipped.values():
        paths.sort()
    return out
