"""The projects opened before, for the first page. Kept in one small file on this computer."""

import json
from datetime import UTC, datetime
from pathlib import Path

from observatory.contracts import load_project
from observatory.runner.store import Store

from . import demo
from . import workspace as ws

KEEP, SHOW = 10, 5


def _file() -> Path:
    return ws.HOME / ("recent-demo.json" if demo.on() else "recent.json")


def _read() -> list[dict]:
    """The saved list. A damaged file counts as empty: it only holds shortcuts."""
    try:
        saved = json.loads(_file().read_text())
    except (OSError, ValueError):
        return []
    return [e for e in saved if isinstance(e, dict) and isinstance(e.get("path"), str)] \
        if isinstance(saved, list) else []


def remember(root: Path, source: str, calls: int) -> None:
    """Put a project at the top of the list. Not being able to never stops it from opening."""
    before = _read()
    known = next((e for e in before if e["path"] == str(root)), {})
    entry = {"path": str(root), "shown": _shown(root, source, known.get("shown")),
             "calls": calls, "opened": datetime.now(UTC).isoformat()}
    kept = [entry, *(e for e in before if e["path"] != str(root))][:KEEP]
    try:
        _file().parent.mkdir(parents=True, exist_ok=True)
        fresh = _file().with_suffix(".tmp")
        fresh.write_text(json.dumps(kept, indent=1))
        fresh.replace(_file())
    except OSError:
        pass


def _shown(root: Path, source: str, before: str | None) -> str:
    """How a person would write it: a repo's link, an example's name, or a folder under ~."""
    source = ws.full_link(source)
    if ws.GITHUB.match(source):
        link = source.rstrip("/").removesuffix(".git")
        return link.removeprefix("https://").removeprefix("git@").replace(":", "/")
    if source.startswith("example:"):
        return "Example project"
    if before:
        return before
    return f"~/{root.relative_to(Path.home())}" if root.is_relative_to(Path.home()) else str(root)


def listing() -> list[dict]:
    """The latest projects that still exist, each with where it was left."""
    there = [e for e in _read() if Path(e["path"]).is_dir()][:SHOW]
    return [{"name": Path(e["path"]).name, "path": e["path"], "shown": e.get("shown", e["path"]),
             "opened": e.get("opened"), "calls": e.get("calls", 0), **_left_off(Path(e["path"]))}
            for e in there]


def _left_off(root: Path) -> dict:
    """The stage a project is at, read from what is saved in it: its latest run, else its tests."""
    obs = ws.obs_dir(root)
    out = {"stage": "calls", "run_id": None, "workload": None}
    try:
        if not (obs / "workloads.yaml").exists():
            return out
        if any(s.cases for s in load_project(obs).cases.values()):
            out["stage"] = "tests"
        db = obs / "runs" / "observatory.db"
        if not db.exists():
            return out
        store = Store(db)
        try:
            run = max(store.list_runs(), key=lambda r: (r.created_at, r.id), default=None)
        finally:
            store.close()
    except Exception:  # noqa: BLE001 - one broken project must not hide the others
        return out
    if run is None:
        return out
    going = not ws._RUNNING.get(run.id, {"done": True})["done"]
    stage = "running" if going else {"waiting": "choose", "done": "results"}.get(
        run.status, "stopped")
    return {"stage": stage, "run_id": run.id, "workload": run.workload_id}
