"""The local app: a FastAPI server on 127.0.0.1 with the React frontend in web/dist."""

import os
import webbrowser
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from observatory.contracts import ContractError, load_project
from observatory.contracts.workload import Priority
from observatory.plan import PlanError

from . import demo, recent, sizecheck
from . import workspace as ws
from .assess import assess

app = FastAPI(title="Observatory")
DIST = Path(__file__).resolve().parents[3] / "web" / "dist"


def _root(path: str) -> Path:
    root = Path(path)
    if not root.is_dir():
        raise HTTPException(404, f"not a folder: {path}")
    return root


def _guard(fn, *args, **kw) -> Any:
    try:
        return fn(*args, **kw)
    except (ws.WorkspaceError, ContractError, PlanError, LookupError, ValueError) as e:
        raise HTTPException(400, str(e)) from e


class Open(BaseModel):
    source: str


class Where(BaseModel):
    path: str


class Entry(BaseModel):
    path: str
    call: str


class Save(BaseModel):
    path: str
    workload: str
    draft: dict
    current: dict
    calls_per_day: int | None = None


class Use(BaseModel):
    path: str
    deployments: list[dict]
    workload: str | None = None
    priority: Priority | None = None


class Traffic(BaseModel):
    path: str
    workload: str
    calls_per_day: int


class Run(BaseModel):
    path: str
    workload: str
    budget_usd: float


class Final(BaseModel):
    path: str
    models: list[str]
    limit_usd: float | None = None  # a new limit for the whole run, when the user agreed to one


class Full(BaseModel):
    path: str
    model: str


@app.get("/api/start")
def start() -> dict:
    """What the first page offers: the projects opened before, and examples to try."""
    return {"recent": recent.listing(), "examples": ws.examples()}


@app.post("/api/open")
def open_project(body: Open) -> dict:
    root = _guard(ws.open_source, body.source)
    found = _guard(ws.scan, root)
    recent.remember(root, body.source, len(found["calls"]))
    return found


class Drafted(Entry):
    drafter: str = ws.DRAFTER


@app.post("/api/tests/preview")
def tests_preview(body: Drafted) -> dict:
    return _guard(ws.draft_preview, _root(body.path), body.call, body.drafter)


class More(Drafted):
    count: int = ws.DRAFT_COUNT
    avoid: list[str] = []


@app.post("/api/tests/draft")
def tests_draft(body: More) -> dict:
    return _guard(ws.draft_tests, _root(body.path), body.call, min(max(body.count, 1), 30),
                  body.avoid, body.drafter)


@app.post("/api/tests/blank")
def tests_blank(body: Entry) -> dict:
    return _guard(ws.blank_tests, _root(body.path), body.call)


@app.get("/api/tests/saved")
def tests_saved(path: str, call: str) -> dict:
    """A call's saved tests, to read and edit again. Nothing is sent or drafted."""
    return _guard(ws.saved_tests, _root(path), call)


@app.get("/api/mode")
def mode() -> dict[str, bool]:
    return {"demo": demo.on()}


@app.get("/api/keys")
def keys() -> dict[str, bool]:
    """Which API keys are set: names and yes or no, never values."""
    return ws.keys()


@app.get("/api/labs")
def labs() -> list[dict]:
    """Labs whose own API can be called directly."""
    return ws.labs()


@app.get("/api/frontier-models")
def frontier() -> list[dict]:
    return _guard(ws.frontier_models)


@app.post("/api/tests/save")
def tests_save(body: Save) -> dict:
    return _guard(ws.save_tests, _root(body.path), body.workload, body.draft, body.current,
                  body.calls_per_day)


@app.get("/api/models")
def models(path: str, workload: str, refresh: bool = False, priority: Priority | None = None,
           also: Annotated[list[str] | None, Query()] = None) -> dict:
    return _guard(ws.candidates, _root(path), workload, refresh, priority, also)


@app.get("/api/models/all")
def models_all(path: str, workload: str, priority: Priority | None = None) -> list[dict]:
    return _guard(ws.every_model, _root(path), workload, priority)


@app.post("/api/models/traffic")
def models_traffic(body: Traffic) -> dict:
    return _guard(ws.set_traffic, _root(body.path), body.workload, body.calls_per_day)


@app.post("/api/models/use")
def models_use(body: Use) -> dict:
    return _guard(ws.use_models, _root(body.path), body.deployments, body.workload,
                  body.priority)


@app.get("/api/run/estimate")
def run_estimate(path: str, workload: str, budget_usd: float = 1.0) -> dict:
    return _guard(ws.estimate, _root(path), workload, budget_usd)


@app.post("/api/run")
def run_start(body: Run) -> dict:
    return {"run_id": _guard(ws.start_run, _root(body.path), body.workload, body.budget_usd)}


@app.get("/api/run")
def run_open(path: str, workload: str) -> dict:
    return _guard(ws.open_run, _root(path), workload)


@app.post("/api/run/{run_id}/final")
def run_final(run_id: str, body: Final) -> dict:
    _guard(ws.start_final, _root(body.path), run_id, body.models, body.limit_usd)
    return {"run_id": run_id}


@app.post("/api/run/{run_id}/full")
def run_full(run_id: str, body: Full) -> dict:
    _guard(ws.full_test, _root(body.path), run_id, body.model)
    return {"run_id": run_id}


@app.get("/api/run/{run_id}/sizes")
def run_sizes(run_id: str, path: str) -> dict:
    return _guard(sizecheck.size_check, _root(path), run_id)


@app.post("/api/run/{run_id}/sizes")
def run_sizes_start(run_id: str, body: Where) -> dict:
    _guard(sizecheck.start, _root(body.path), run_id)
    return {"run_id": run_id}


@app.get("/api/run/{run_id}")
def run_status(run_id: str, path: str) -> dict:
    return _guard(ws.run_status, _root(path), run_id)


@app.get("/api/assessment/{run_id}")
def assessment(run_id: str, path: str) -> dict:
    project = _guard(load_project, ws.obs_dir(_root(path)))
    return _guard(assess, project, run_id)


if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{rest:path}")
    def spa(rest: str) -> FileResponse:
        # Ask every time: a page kept from an old build would point at that build's files.
        return FileResponse(DIST / "index.html", headers={"Cache-Control": "no-cache"})


def main() -> None:
    import uvicorn
    port = int(os.environ.get("OBSERVATORY_PORT", "8765"))
    if os.environ.get("OBSERVATORY_NO_BROWSER") is None:
        webbrowser.open(f"http://127.0.0.1:{port}")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
