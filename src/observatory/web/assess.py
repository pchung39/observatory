"""The assessment: can an open-weight model do this job, all of it or some part of it?

Fixed rules over graded results, never a model's opinion:
- per model: passed, broken (cases the current model got right and it got wrong), fixed,
  critical failures, cost per call and per month, median latency
- per part of the work (a test tag): whether the model matches the current model there, so a
  model that fails the whole job can still take over the parts it handles
- a verdict: replace, replace part, or not yet
"""

import statistics
from collections import defaultdict

from observatory.contracts import Project
from observatory.report.terminal import _fail_line, build, cell_kind

SMALL = 30  # fewer tests than this: say plainly that it spots problems but cannot rule them out


def assess(project: Project, run_id: str) -> dict:
    rep = build(project, run_id)
    view, inc = rep.view, rep.incumbent
    w = project.workload(view.workload_id)
    per_day = w.traffic.calls_per_day if w.traffic else None
    cases = [view.cases[c] for c in view.run_case_ids]

    def cell(dep: str, cid: str) -> dict:
        r = view.results.get(dep, {}).get(cid)
        if r is None:
            return {"kind": "missing", "answer": None, "detail": "no result"}
        kind = cell_kind(r)
        return {"kind": kind, "answer": r.trial.output_text,
                "detail": "passed" if kind == "pass" else _fail_line(view.cases[cid], r),
                "ms": r.trial.total_ms, "cost": r.trial.cost_usd}

    grid = {d: {c.id: cell(d, c.id) for c in cases} for d in view.trials}
    models = []
    for d in view.trials:
        row = rep.rows[d]
        cells = grid[d]
        times = [c["ms"] for c in cells.values() if c.get("ms") is not None]
        cost = row.cost_per_case
        entry = {"id": d, "name": rep.names[d], "current": d == inc,
                 "passed": row.passed, "total": row.cases, "errors": row.errors,
                 "cost_per_call": cost, "monthly_cost": cost * per_day * 30
                 if cost is not None and per_day else None,
                 "median_ms": statistics.median(times) if times else None}
        if d != inc and inc in grid:
            pair = rep.pairs.get(d)
            broken = [c.id for c in cases if grid[inc][c.id]["kind"] == "pass"
                      and cells[c.id]["kind"] != "pass"]
            fixed = [c.id for c in cases if grid[inc][c.id]["kind"] != "pass"
                     and cells[c.id]["kind"] == "pass"]
            critical = list(pair.critical_failures) if pair else []
            parts = _parts(cases, grid[inc], cells)
            base = rep.rows[inc].cost_per_case
            saving = 1 - cost / base if cost is not None and base else None
            entry |= {"broken": broken, "fixed": fixed, "critical": critical, "parts": parts,
                      "saving": saving,
                      "format_only": sum(cells[c]["kind"] == "format" for c in broken)}
            entry |= _verdict(entry, parts)
        models.append(entry)
    candidates = [m for m in models if not m["current"]]
    best = max(candidates, key=lambda m: (_rank(m["verdict"]), m.get("saving") or 0),
               default=None)
    return {"run_id": run_id, "workload": view.workload_id, "description": w.description,
            "tests": [{"id": c.id, "tags": c.tags, "critical": c.critical, "input": c.input,
                       "expect": [e.model_dump(mode="json") for e in c.expect]}
                      for c in cases],
            "models": models, "grid": grid, "best": best["id"] if best else None,
            "headline": _headline(best, models), "offline": rep.offline,
            "caveat": (f"{len(cases)} tests are enough to spot problems, not to rule them out. "
                       "Add tests for the cases that matter most before switching.")
            if len(cases) < SMALL else None,
            "raw": str(project.root / "runs" / run_id / "raw")}


def _parts(cases, current: dict, cand: dict) -> list[dict]:
    by: dict[str, list] = defaultdict(list)
    for c in cases:
        for tag in c.tags or ["untagged"]:
            by[tag].append(c)
    out = []
    for tag, cs in sorted(by.items()):
        cur = sum(current[c.id]["kind"] == "pass" for c in cs)
        got = sum(cand[c.id]["kind"] == "pass" for c in cs)
        broke = [c.id for c in cs if current[c.id]["kind"] == "pass"
                 and cand[c.id]["kind"] != "pass"]
        crit = [c.id for c in cs if c.critical and cand[c.id]["kind"] != "pass"]
        out.append({"tag": tag, "tests": len(cs), "current_passed": cur, "passed": got,
                    "broken": broke, "can_move": not broke and not crit and got >= cur})
    return out


def _verdict(m: dict, parts: list[dict]) -> dict:
    movable = [p["tag"] for p in parts if p["can_move"]]
    if not m["broken"] and not m["critical"] and m["errors"] == 0:
        return {"verdict": "replace", "why": "It passed every test your current model passed"
                + (f", and {len(m['fixed'])} it missed" if m["fixed"] else "")
                + ", with no critical failures."}
    if movable and not m["critical"]:
        return {"verdict": "partial", "movable": movable,
                "why": f"It matches your current model on {', '.join(movable)}, but not on "
                       f"the rest ({len(m['broken'])} tests broken)."}
    reasons = []
    if m["critical"]:
        reasons.append(f"{len(m['critical'])} critical failure(s)")
    if m["broken"]:
        reasons.append(f"{len(m['broken'])} tests your current model passes"
                       + (f" ({m['format_only']} only the format)" if m["format_only"] else ""))
    if m["errors"]:
        reasons.append(f"{m['errors']} calls got no answer")
    return {"verdict": "not_yet", "why": "It fails " + "; ".join(reasons) + "."}


def _rank(v: str) -> int:
    return {"replace": 2, "partial": 1}.get(v, 0)


def _headline(best: dict | None, models: list[dict]) -> str:
    if best is None:
        return "Only the current model ran."
    cur = next(m for m in models if m["current"])
    save = f", {best['saving']:.0%} cheaper" if best.get("saving") else ""
    if best["verdict"] == "replace":
        return (f"{best['name']} can do this job: {best['passed']}/{best['total']} tests, "
                f"against {cur['passed']}/{cur['total']} for {cur['name']}{save}.")
    if best["verdict"] == "partial":
        return (f"{best['name']} can take over part of this job "
                f"({', '.join(best['movable'])}){save}. Keep {cur['name']} for the rest.")
    return f"No open-weight model tested can do this job yet. Keep {cur['name']}."
