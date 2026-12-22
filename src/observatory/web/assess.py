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

from observatory.contracts import Project, RequestTemplate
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
        kind, detail = cell_kind(r), None
        if kind != "pass" and r.trial.finish_reason == "length":
            kind = "cutoff"
            n = r.trial.output_tokens
            detail = (f"{cid}: ran out of room{f' after {n} tokens' if n else ''} "
                      "before finishing its answer")
        return {"kind": kind, "answer": r.trial.output_text,
                "detail": "passed" if kind == "pass" else detail or _fail_line(view.cases[cid], r),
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
                 "cutoff": sum(c["kind"] == "cutoff" for c in cells.values()),
                 "cap": w.request.max_tokens,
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
    health = _health(models)
    if health:  # nothing sound to compare with, so no model gets a verdict
        for m in candidates:
            m |= {"verdict": "unclear"}
            m.pop("movable", None)
    best = None if health else _best(candidates)
    headline, subline = _headline(best, models)
    deps = {d.id: d for d in project.deployments}
    switch = None
    if best is not None and best["verdict"] != "not_yet":
        d = deps[best["id"]]
        switch = {"name": best["name"], "model": d.model, "host": d.host,
                  "base_url": d.base_url, "key_env": d.api_key_env, "params": d.params,
                  "where": w.sources, "parts": best.get("movable")}
    return {"run_id": run_id, "workload": view.workload_id, "description": w.description,
            "tests": [{"id": c.id, "tags": c.tags, "critical": c.critical, "input": c.input,
                       "expect": [e.model_dump(mode="json") for e in c.expect]}
                      for c in cases],
            "models": models, "grid": grid, "best": best["id"] if best else None,
            "headline": headline, "subline": subline, "offline": rep.offline,
            "health": health, "fidelity": _fidelity(w.request), "switch": switch,
            "next": _next(best, models, len(cases)),
            "calls_per_month": per_day * 30 if per_day else None,
            "raw": str(project.root / "runs" / run_id / "raw")}


def _next(best: dict | None, models: list[dict], n_tests: int) -> list[dict]:
    """What to do with the verdict, most useful first. Each step names one action the app offers:
    copy (the settings to switch), tests, models or rerun."""
    cur = next(m for m in models if m["current"])
    more = {"title": "Add more tests",
            "text": f"{n_tests} tests can show a problem but cannot rule one out. Add the cases "
                    "you most fear getting wrong, then run again.", "action": "tests"}
    if best is None:
        return [{"title": "Check the expected answers",
                 "text": f"Read what {cur['name']} answered on the tests it failed. If its answer "
                         "is fine, the test is wrong.", "action": "grid"},
                {"title": "Fix the tests and run again",
                 "text": "Correct the wrong answers, or remove tests that ask for something your "
                         "app doesn't.", "action": "tests"}]
    if best["verdict"] == "not_yet":
        steps = [{"title": "Read the failed tests",
                  "text": "If the expected answer is wrong, fix it and run again. If the "
                          "model is wrong, that is your answer for now.", "action": "grid"},
                 {"title": "Try other open models",
                  "text": "New open models arrive every few weeks. Pick different ones and "
                          "run the same tests.", "action": "models"}]
        return steps + ([more] if n_tests < SMALL else [])
    if best["verdict"] == "replace":
        first = {"title": f"Try this call on {best['name']}",
                 "text": "Change the settings below. Nothing else in your code moves."}
    else:
        first = {"title": f"Try part of this call on {best['name']}",
                 "text": f"It matched {cur['name']} on {_join(best['movable'])} requests. Your "
                         "app needs a way to tell those apart and send only them."}
    steps = [first | {"action": "copy"}]
    if n_tests < SMALL:
        steps.append(more)
    steps.append({"title": "Start with a small share of traffic",
                  "text": f"Send a few percent of real requests to {best['name']} and compare "
                          f"its answers with {cur['name']} before you move the rest.",
                  "action": "rollout"})
    return steps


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


def _n(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _verdict(m: dict, parts: list[dict]) -> dict:
    """The verdict and its reasons, each a short sentence a person can check against the grid."""
    movable = [p["tag"] for p in parts if p["can_move"]]
    problems = []
    if m["critical"]:
        problems.append(f"Missed {_n(len(m['critical']), 'critical test')}")
    if m["broken"]:
        fmt = f" ({m['format_only']} only the format)" if m["format_only"] else ""
        problems.append(f"Wrong on {_n(len(m['broken']), 'test')} your model gets right{fmt}")
    if m["cutoff"]:
        problems.append(f"{_n(m['cutoff'], 'answer')} cut off by "
                        + (f"your app's {m['cap']}-token limit" if m.get("cap")
                           else "the length limit"))
    if m["errors"]:
        problems.append(f"No answer on {_n(m['errors'], 'call')}")
    if not m["broken"] and not m["critical"] and m["errors"] == 0:
        reasons = ["Right on every test your model gets right"]
        if m["fixed"]:
            reasons.append(f"Also right on {_n(len(m['fixed']), 'test')} your model misses")
        reasons.append("No critical misses")
        verdict = "replace"
    elif movable and not m["critical"]:
        reasons = [f"Matches your model on {_join(movable)}"] + problems
        verdict = "partial"
    else:
        reasons, verdict = problems, "not_yet"
    out = {"verdict": verdict, "reasons": reasons, "why": "; ".join(reasons) + "."}
    if verdict == "partial":
        out["movable"] = movable
    return out


def _best(candidates: list[dict]) -> dict | None:
    """The best verdict, then the biggest saving. When none is ready, the most tests right."""
    return max(candidates, default=None, key=lambda m: (
        _rank(m["verdict"]), m["passed"] if m["verdict"] == "not_yet" else 0,
        m.get("saving") or 0))


def _rank(v: str) -> int:
    return {"replace": 2, "partial": 1}.get(v, 0)


def _headline(best: dict | None, models: list[dict]) -> tuple[str, str]:
    """One short verdict sentence, and one line of detail under it."""
    if best is None:
        if len(models) == 1:
            return "Only your current model ran.", "Add open models to compare."
        return "No verdict yet.", _health(models) or ""
    cur = next(m for m in models if m["current"])
    if best["verdict"] == "replace":
        found = "problems found" if best["passed"] == best["total"] else "new mistakes"
        return (f"{best['name']}: no {found} in {_n(best['total'], 'test')}.",
                f"Right on every test {cur['name']} gets right.")
    if best["verdict"] == "partial":
        return (f"{best['name']} matched on part of this job.",
                f"Move {_join(best['movable'])} requests, and keep {cur['name']} for the rest.")
    first = best["reasons"][0].lower() if best.get("reasons") else "fell short"
    return (f"Keep {cur['name']} for now.",
            f"{best['name']} came closest: {first}.")


def _fidelity(r: RequestTemplate) -> str | None:
    """Say when the tests did not send exactly what the app sends."""
    left_out = "; ".join(r.not_copied)
    if r.copied is False:
        return ("The prompt in these tests was reconstructed, not read from your code, so the "
                f"results may not match your app. Not copied: {left_out or 'the prompt'}.")
    return f"These tests left out something your app sends: {left_out}." if left_out else None


def _health(models: list[dict]) -> str | None:
    """Say when the results say more about the tests or the setup than about the models."""
    cur = next((m for m in models if m["current"]), None)
    if cur is None or not cur["total"]:
        return None
    if cur["cutoff"] * 2 >= cur["total"]:
        return (f"{cur['cutoff']} of {cur['name']}'s answers were cut off by the length limit, "
                "so these results do not measure quality. "
                + (f"Your app allows {cur['cap']} tokens." if cur.get("cap")
                   else "Run again with more room."))
    if cur["passed"] * 2 < cur["total"]:
        return (f"Your current model, {cur['name']}, passed only {cur['passed']} of "
                f"{cur['total']} tests. Check that the tests ask for what your app really "
                "expects before trusting the comparison.")
    return None
