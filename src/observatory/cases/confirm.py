"""Confirming cases: the developer, in their own terminal, approves each expected answer.

An agent drafts cases with `confirmed: false`. Only `observatory cases confirm`, run in an
interactive terminal, flips them, one at a time after showing the case. Each confirmation is
appended to `.observatory/confirmations.jsonl` with a fingerprint of what was approved: the
case without its `confirmed` flag, plus the bytes of its input files. A case whose fingerprint
no longer matches changed after it was confirmed; one with no record was confirmed by editing
the file by hand. Neither can be told apart from a real confirmation by the YAML alone.

The YAML is edited as text, one line per case, so comments, anchors and layout survive. The
result is parsed again and must differ from the original in that one flag only.
"""

import hashlib
import json
import os
import re
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import yaml

from observatory.contracts import Project
from observatory.contracts.case import Case, CaseFile

RECORDS = "confirmations.jsonl"
State = Literal["draft", "confirmed", "by hand", "changed"]


class ConfirmError(Exception):
    """A case could not be confirmed safely; the file is unchanged."""


def interactive() -> bool:
    """A person at a terminal. Agents and scripts run without one."""
    return sys.stdin.isatty() and sys.stdout.isatty()


def fingerprint(case: Case, repo: Path) -> str:
    data = case.model_dump(mode="json", by_alias=True, exclude={"confirmed"})
    files = {}
    for name, rel in sorted(case.files.items()):
        path = repo / rel
        files[name] = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() \
            else "missing"
    text = json.dumps({"case": data, "files": files}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def records(root: Path) -> dict[tuple[str, str], str]:
    """(workload, case id) -> the fingerprint of its latest confirmation."""
    out: dict[tuple[str, str], str] = {}
    path = root / RECORDS
    if not path.exists():
        return out
    for line in path.read_text().splitlines():
        if line.strip():
            rec = json.loads(line)
            out[(rec["workload"], rec["case"])] = rec["fingerprint"]
    return out


def status(project: Project, workload_id: str) -> dict[str, State]:
    recs = records(project.root)
    out: dict[str, State] = {}
    for c in project.cases[workload_id].cases if workload_id in project.cases else []:
        seen = recs.get((workload_id, c.id))
        if seen is not None and seen != fingerprint(c, project.repo):
            out[c.id] = "changed"
        elif not c.confirmed:
            out[c.id] = "draft"
        else:
            out[c.id] = "confirmed" if seen is not None else "by hand"
    return out


def changed(project: Project, workload_id: str, cases: list[Case]) -> list[str]:
    st = status(project, workload_id)
    return [c.id for c in cases if st.get(c.id) == "changed"]


def case_file(root: Path, workload_id: str) -> Path:
    for path in sorted((root / "cases").glob("*.yaml")):
        data = yaml.safe_load(path.read_text())
        if isinstance(data, dict) and data.get("workload") == workload_id:
            return path
    raise ConfirmError(f"no cases file for {workload_id}")


def set_confirmed(path: Path, case_id: str) -> None:
    """Flip one case's `confirmed: false` to true, touching nothing else."""
    original = path.read_text()
    lines = original.splitlines(keepends=True)
    name = re.escape(case_id)
    head = re.compile(rf"^(\s*)-\s+id:\s*['\"]?{name}['\"]?\s*(#.*)?$")
    start = next((i for i, x in enumerate(lines) if head.match(x.rstrip("\n"))), None)
    if start is None:
        if any(re.match(rf"^\s*-\s*\{{.*\bid:\s*['\"]?{name}['\"]?\s*[,}}]", x) for x in lines):
            raise ConfirmError(f"case {case_id} is written on one line (flow style); rewrite it "
                               "one key per line so it can be confirmed safely")
        raise ConfirmError(f"case {case_id} does not start with `- id: {case_id}` on its own "
                           "line; rewrite it one key per line so it can be confirmed safely")
    indent = len(head.match(lines[start].rstrip("\n")).group(1))  # type: ignore[union-attr]
    end = len(lines)
    for i in range(start + 1, len(lines)):
        text = lines[i].rstrip("\n")
        if not text.strip() or text.lstrip().startswith("#"):
            continue
        lead = len(text) - len(text.lstrip())
        if lead < indent or (lead == indent and text.lstrip().startswith("-")):
            end = i
            break
    flag = re.compile(r"^(\s*)confirmed:\s*false(\s*(#.*)?)$")
    hits = [i for i in range(start, end) if flag.match(lines[i].rstrip("\n"))]
    if len(hits) != 1:
        raise ConfirmError(f"case {case_id}: expected one `confirmed: false` line, found "
                           f"{len(hits)}")
    i = hits[0]
    m = flag.match(lines[i].rstrip("\n"))
    assert m is not None
    newline = "\n" if lines[i].endswith("\n") else ""
    lines[i] = f"{m.group(1)}confirmed: true{m.group(2)}{newline}"
    updated = "".join(lines)
    _same_but_confirmed(original, updated, case_id)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".confirm-", suffix=".yaml")
    with os.fdopen(fd, "w") as f:
        f.write(updated)
    os.replace(tmp, path)


def _same_but_confirmed(before: str, after: str, case_id: str) -> None:
    old = CaseFile.model_validate(yaml.safe_load(before))
    new = CaseFile.model_validate(yaml.safe_load(after))
    want = [c.model_copy(update={"confirmed": True}) if c.id == case_id else c
            for c in old.cases]
    if new.cases != want or new.workload != old.workload:
        raise ConfirmError(f"confirming {case_id} would change more than its flag; the file is "
                           "unchanged")


def confirm_case(project: Project, workload_id: str, case: Case) -> None:
    """Flip the flag if needed, then record what was approved."""
    path = case_file(project.root, workload_id)
    if not case.confirmed:
        set_confirmed(path, case.id)
    rec = {"workload": workload_id, "case": case.id,
           "fingerprint": fingerprint(case.model_copy(update={"confirmed": True}), project.repo),
           "at": datetime.now(UTC).isoformat(timespec="seconds")}
    with (project.root / RECORDS).open("a") as f:
        f.write(json.dumps(rec) + "\n")
