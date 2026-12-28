"""Does a saved run still say something about the call as it is now?

A result counts only when a new run would ask the same thing: the same tests, prompt, settings,
answer limit and current model. Names, tags, prices and traffic can change freely, since no answer
depends on them.
"""

from typing import Any

from observatory.contracts import Case, Deployment, Project, Run, Workload
from observatory.runner.render import case_hash

NOT_SENT = {"copied", "not_copied"}  # notes about the prompt, not part of it


def _asks(w: Workload) -> tuple[Any, ...]:
    return w.request.model_dump(exclude=NOT_SENT), w.parsing, w.critical_errors


def _grades(c: Case) -> tuple[Any, ...]:
    return c.expect, c.known_wrong, c.critical


def _answers_as(d: Deployment) -> dict[str, Any]:
    """Everything about a model that can change its answers."""
    return d.model_dump(exclude={"id", "name", "price", "context", "api_key_env",
                                 "public_score"})


def why_not(project: Project, run: Run, output_cap: int | None = None) -> str | None:
    """Why a run no longer counts, as the end of "Your last results aren't used because ...".
    None when it still does."""
    if run.status not in ("done", "waiting"):  # a waiting run has finished its tryout
        return "that run didn't finish"
    if run.workload is None:
        return "that run is from before Observatory kept a copy of its tests"
    w = project.workload(run.workload_id)
    if _asks(run.workload) != _asks(w):
        return "the prompt or its settings changed since"
    now = {c.id: c for c in project.cases[w.id].cases if c.confirmed and c.split == "dev"}
    then = {c.id: c for c in run.cases}
    if set(now) != set(then) or any(
            _grades(c) != _grades(then[i])
            or case_hash(w, c, project.repo) != run.case_hashes.get(i) for i, c in now.items()):
        return "the tests changed since"
    if output_cap is not None and run.max_output_tokens != output_cap:
        return "the answer limit changed since"
    current = next((d for d in run.deployments if d.role == "incumbent"), None)
    if current is None or _answers_as(current) != _answers_as(project.incumbent):
        return "your current model changed since"
    return None
