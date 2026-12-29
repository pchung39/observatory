"""The size check: which size of a model fits this job?

After a run, every open model that took all the tests and comes in other sizes can have those sizes
take the same tests, in the same run. Nothing already answered is sent again. Fixed rules then say,
for each family:
- a size does the job when it is a match, by the assessment's own rule
- the right size is the matching one that does best on what matters most to the user. Smaller is
  not always cheaper or faster, so when a smaller one matches too, the page says why it lost
- every size is tested, not only the next one down: a middle size can fail where a smaller one
  does not
"""

import re
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from observatory.catalog.merge import load_licenses, load_patches, resolve
from observatory.contracts import Deployment, Project, Run, load_project
from observatory.contracts.catalog import CatalogModel, Source
from observatory.contracts.workload import Priority
from observatory.plan import Plan, load_plan, rest_of, with_more, write_plan
from observatory.report.terminal import as_run, load_view
from observatory.runner.run import resume_run
from observatory.runner.store import Store
from observatory.selection.deploy import deployment_for
from observatory.selection.eligibility import Candidate, eligible
from observatory.selection.picks import as_pick, best_host
from observatory.selection.profile import profile
from observatory.selection.sizes import label, siblings, size
from observatory.web import demo
from observatory.web import workspace as ws
from observatory.web.assess import SMALL, _best, _matters, assess

NEAR = 2  # this many tests apart can be luck when there are few of them
UNKNOWN = "its host doesn't publish its precision, so it may be compressed"


def _route(d: Deployment) -> str:
    return d.model.split(":", 1)[0]


def _listed(p: Project, w: str, cap: int, priority: Priority
            ) -> tuple[list[CatalogModel], dict[str, tuple[Candidate, int]], dict[str, str]]:
    """Every model in the list, the host each could run on (with how many others could), and why
    each of the rest cannot be tested."""
    prof = profile(p, w, cap)
    if demo.on():
        prof, elig = demo.field(prof, p.incumbent, every_size=True)
        fits: dict[str, list[Candidate]] = {}
        for c in elig.eligible:
            fits.setdefault(c.model.id, []).append(c)
        models, why = [cs[0].model for cs in fits.values()], {}
    else:
        now = datetime.now(UTC)
        cat, _ = ws._catalog(p.root, now, False)
        resolved = resolve(cat, load_patches(p.root / "catalog"))
        asked = p.workload(w).constraints
        # A host with no published precision is used only for a size no other host can run.
        loose = asked.model_copy(update={"precisions": [*asked.precisions, "unknown"]})
        fits, why = {}, {}
        for constraints in (asked, loose):
            elig = eligible(resolved, prof, constraints, load_licenses(), now=now)
            found: dict[str, list[Candidate]] = {}
            for c in elig.eligible:
                found.setdefault(c.model.id, []).append(c)
            fits = found | fits
        rules: dict[str, list[str]] = {}
        for x in elig.excluded:
            rules.setdefault(x.model_id, []).append(x.rule)
        for mid, rs in rules.items():
            rule = max(dict.fromkeys(rs), key=rs.count)
            why[mid] = ws.RULE_LABELS.get(rule, rule.replace("_", " "))
        models = resolved.catalog.models
    return models, {i: (best_host(cs, prof, priority), len(cs) - 1)
                    for i, cs in fits.items()}, why


def _family_name(names: list[str]) -> str:
    """What the names have in common, in whole words: "Qwen3.5" for Qwen3.5 9B and Qwen3.5 27B."""
    parts = [re.split(r"([\s-]+)", n) for n in names]
    same = []
    for words in zip(*parts, strict=False):
        if len({w.lower() for w in words}) > 1:
            break
        same.append(words[0])
    return "".join(same).strip(" -") or names[0]


BETTER = {"cost": "costs less", "first_word": "starts answering sooner",
          "full_answer": "answers faster", "quality": "gets more tests right"}


def _verdict(name: str, rows: list[dict], results: dict[str, dict], priority: Priority,
             n_tests: int) -> dict:
    """Which size fits, once all that can be tested are."""
    if any(r["state"] == "ready" for r in rows):
        return {"fit": None, "smallest": None, "title": None, "text": None, "note": None}
    took = [r for r in rows if r["state"] == "tested"]
    matching = [r for r in took if r["match"]]
    if not matching:
        top = max(took, key=lambda r: r["passed"])
        return {"fit": None, "smallest": None, "note": None,
                "title": f"No size of {name} does this job yet.",
                "text": f"{top['name']} came closest, with {top['passed']} of {top['total']} "
                        "tests right."}
    small = matching[0]
    best = _best([results[r["id"]] for r in matching], priority)
    assert best is not None
    fit = next(r for r in matching if r["id"] == best["id"])
    if fit is small:
        text = ("It's the smallest one, and it does the job." if fit is took[0] else
                "It's the smallest one that does the job.")
        dearer = [r for r in matching if r is not fit]
        if dearer and all(_matters(best, priority) < _matters(results[r["id"]], priority)
                          for r in dearer):
            text += f" It also {BETTER[priority]} than the bigger one" \
                    f"{'s' if len(dearer) > 1 else ''} that can."
    else:
        mine = results[small["id"]]
        reason = (BETTER[priority] if _matters(best, priority) < _matters(mine, priority) else
                  "makes no new mistakes" if best["verdict"] != mine["verdict"] else "costs less")
        text = f"{small['name']} is smaller and does the job too, but {fit['name']} {reason}."
    near = [r for r in took if not r["match"] and 0 <= small["passed"] - r["passed"] <= NEAR
            and r["size_b"] < small["size_b"]] if n_tests < SMALL else []
    note = (f"{' and '.join(r['label'] for r in near)} came close. On {n_tests} tests, one or two "
            "wrong answers can be luck, so add tests to be sure.") if near else None
    return {"fit": fit["id"], "smallest": small["id"], "note": note, "text": text,
            "title": f"{fit['name']} is the right size."}


def _look(root: Path, run_id: str) -> tuple[dict, Project, Run, Plan | None, list[Deployment],
                                            list[str]]:
    """The size check as shown, and what starting it needs: the run as it was, the models to add,
    and those that went out in the tryout and get the rest of the tests."""
    today = load_project(ws.obs_dir(root))
    run, _ = ws._run_and_spent(today, run_id)
    p = as_run(today, run)
    running = not ws._RUNNING.get(run_id, {"done": True})["done"]
    nothing = {"families": [], "offer": None, "running": running}
    if running:  # half the answers are not a result
        return nothing, p, run, None, [], []
    a = assess(today, run_id)
    took = [x for x in a["models"] if not x["current"]]
    path = p.root / "plans" / f"{run.plan_id}.yaml"
    if a["health"] or not took or run.workload is None or not path.exists():
        return nothing, p, run, None, [], []
    plan = load_plan(path)
    priority: Priority = run.workload.priority
    models, hosts, why = _listed(p, run.workload_id, run.max_output_tokens, priority)
    prof = profile(p, run.workload_id, run.max_output_tokens)
    results = {x["id"]: x for x in took}
    ran = {_route(d): d for d in p.deployments if d.role != "incumbent"}
    known = {x.id: x for x in models}
    for mid, d in ran.items():  # one the list no longer has still has a name to go by
        known.setdefault(mid, CatalogModel(
            id=mid, name=d.display_name, family=mid.split("/")[0],
            sources=[Source(kind="fetched", url="run", at=datetime.now(UTC))]))
    every = len(a["tests"])
    # a size whose check was cut short still has some tests to take
    answered = load_view(today, run_id).results
    short = {i: every - len(answered.get(i, {})) for i in run.sizes if i not in results}
    finished = [mid for mid, d in ran.items() if d.id in results]

    families, seen, new, rest = [], set(), [], []
    for mid in sorted(finished, key=lambda i: list(results).index(ran[i].id)):
        if mid in seen:
            continue
        # for each size: the one that was tested, else one that can be, else the newest
        sizes = siblings(known[mid], known.values(), lambda i: 2 if i in ran else i in hosts)
        rows = []
        for x in sizes:
            d, s = ran.get(x.id), size(x)
            row: dict[str, Any] = {
                "model": x.id, "name": (d.display_name if d else x.name).strip(), "label": label(s),
                "size_b": s.total_b, "active_b": s.active_b, "id": d.id if d else None,
                "match": None, "passed": None, "total": None, "why": None, "caution": None}
            if d and d.id in results:
                r = results[d.id]
                row |= {"state": "tested", "passed": r["passed"], "total": r["total"],
                        "match": r["verdict"] in ("replace", "close")}
            elif d:
                row["state"] = "ready"
            elif x.id in hosts:
                c, others = hosts[x.id]
                made = deployment_for(as_pick(c, others, prof, priority, "size", label(s)), prof,
                                      schema=None)
                if demo.on():
                    made = Deployment.model_validate(demo.offline(made.model_dump(mode="json")))
                row |= {"state": "ready", "id": made.id, "caution": None if made.precision
                        and made.precision != "unknown" else UNKNOWN}
                new.append(made)
            else:
                row |= {"state": "unfit", "why": why.get(x.id, "no host runs it")}
            rows.append(row)
        seen |= {r["model"] for r in rows}
        rest += [r["id"] for r in rows if r["state"] == "ready" and r["model"] in ran]
        if sum(r["state"] != "unfit" for r in rows) > 1:
            name = _family_name([r["name"] for r in rows])
            families.append({"name": name, "rows": rows}
                            | _verdict(name, rows, results, priority, every))
    offer = None
    if new or rest:
        more = with_more(plan, replace(p, deployments=[*p.deployments, *new]),
                         [d.id for d in new]) if new else plan
        added = more.deployments[len(plan.deployments):]
        rests = [rest_of(plan, i, with_current=False) for i in rest if i not in short]
        for d in plan.deployments:
            if d.id in short:
                rests.append((short[d.id], d.ceiling_usd * short[d.id] / d.requests))
        offer = {"sizes": len(new) + len(rest),
                 "calls": sum(d.requests for d in added) + sum(c for c, _ in rests),
                 "typical_usd": sum(d.typical_usd for d in added) + sum(
                     d.typical_usd * short[d.id] / d.requests if d.id in short
                     else d.rest_typical_usd for d in plan.deployments if d.id in rest),
                 "max_usd": sum(d.ceiling_usd for d in added) + sum(u for _, u in rests),
                 "hosts": sorted({d.host for d in new if d.host})}
        plan = more
    return {"families": families, "offer": offer, "running": False}, p, run, plan, new, rest


def size_check(root: Path, run_id: str) -> dict:
    """Every family of sizes in this run, what is known about each, and what testing the rest
    would take. No families: none of the models comes in another size that can be tested."""
    return _look(root, run_id)[0]


def start(root: Path, run_id: str) -> None:
    """Send every test to every size not tested yet, in the same run and on its own tests. The
    user has seen what it could cost, so the run's limit goes up by just that."""
    with ws._ONE_FINAL:
        look, p, run, plan, new, rest = _look(root, run_id)
        if look["running"]:
            raise ws.WorkspaceError("This run is still going. Try again when it's done.")
        offer = look["offer"]
        if offer is None or plan is None:
            raise ws.WorkspaceError("There is no other size to test.")
        p = replace(p, deployments=[*p.deployments, *new])
        if demo.on():
            demo.write_scripts(p.root, run.workload_id, p)
        if new:
            write_plan(p, plan)
        ids = [d.id for d in new]
        run = run.model_copy(update={
            "plan_id": plan.id, "deployments": p.deployments, "sizes": [*run.sizes, *ids],
            "deployment_ids": [*run.deployment_ids, *ids], "status": "running",
            "budget_usd": None if run.budget_usd is None else run.budget_usd + offer["max_usd"],
            "finalists": None if run.finalists is None else list(
                dict.fromkeys([*run.finalists, *rest, *ids]))})
        store = Store(p.root / "runs" / "observatory.db")
        try:
            store.update_run(run)
        finally:
            store.close()
        ws._in_background(run_id, offer["calls"], lambda factory: resume_run(
            p, run_id, provider_factory=factory))
