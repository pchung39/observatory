"""The assessment: can an open-weight model do this job?

Fixed rules over graded results, never a model's opinion:
- per model: passed, broken (cases the current model got right and it got wrong), fixed,
  critical failures, cost per call and per month, median latency
- a verdict: replace (no new mistakes) or close (as many right as yours, no critical miss, but some
  new mistakes to read first), both shown as a match, or not yet
"""

import math
import statistics

from observatory.contracts import Project, RequestTemplate
from observatory.contracts.workload import Priority
from observatory.plan import load_plan, rest_of
from observatory.report.terminal import (
    Report,
    RunView,
    _fail_line,
    build,
    cell_kind,
    tryout_of,
    why_out,
)
from observatory.selection.tryout import Decision, measured
from observatory.web.snippet import call_code, language_of
from observatory.web.timing import (
    cost_per_right,
    sent_request,
    split_time,
    thinking,
    why_faster,
    writing_speed,
)

SMALL = 30  # fewer tests than this: say plainly that it spots problems but cannot rule them out


def grade_grid(view: RunView) -> dict[str, dict[str, dict]]:
    """What became of every test on every model. Needs no comparison between models, so it also
    works while a run is still going; an answer that is not in yet is "missing"."""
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
                "calls": [c.model_dump() for c in r.trial.tool_calls or []],
                "detail": "passed" if kind == "pass" else detail or _fail_line(view.cases[cid], r),
                "ms": r.trial.total_ms, "cost": r.trial.cost_usd}

    return {d: {c: cell(d, c) for c in (view.tryout if view.went_out(d) else view.run_case_ids)}
            for d in view.trials}


def assess(project: Project, run_id: str) -> dict:
    rep = build(project, run_id)
    view, inc = rep.view, rep.incumbent
    w = view.project.workload(view.workload_id)
    per_day = w.traffic.calls_per_day if w.traffic else None
    grid = grade_grid(view)
    out = _out(project, rep)
    stopped = bool(view.tryout) and not view.finalists  # nobody went on, so nor did the rest
    cases = [view.cases[c] for c in (view.tryout if stopped else view.run_case_ids)]
    models = []
    for d in view.trials:
        if view.went_out(d) or stopped and d != inc:
            continue
        row = rep.rows[d]
        cells = grid[d]
        times = [c["ms"] for c in cells.values() if c.get("ms") is not None]
        cost = row.cost_per_case
        trials = view.trials[d]
        median = statistics.median(times) if times else None
        entry = {"id": d, "name": rep.names[d], "current": d == inc,
                 "size_only": d in view.sizes,
                 "passed": row.passed, "total": row.cases, "errors": row.errors,
                 "cutoff": sum(c["kind"] == "cutoff" for c in cells.values()),
                 "cap": w.request.max_tokens,
                 "cost_per_call": cost, "monthly_cost": cost * per_day * 30
                 if cost is not None and per_day else None,
                 "median_ms": median, "time": (parts := split_time(trials, median)),
                 # from the parts shown, so the page and the verdict use the same number
                 "first_word_ms": median - parts["writing_ms"] if parts and median is not None
                 else measured(trials, "first_word"),
                 "thinking": thinking(sent_request(project.root, trials), trials),
                 "writing_speed": writing_speed(trials),
                 "cost_per_right": cost_per_right(trials, row.passed)}
        if d != inc and inc in grid:
            pair = rep.pairs.get(d)
            broken = [c.id for c in cases if grid[inc][c.id]["kind"] == "pass"
                      and cells[c.id]["kind"] != "pass"]
            fixed = [c.id for c in cases if grid[inc][c.id]["kind"] != "pass"
                     and cells[c.id]["kind"] == "pass"]
            critical = list(pair.critical_failures) if pair else []
            shared = list(pair.shared_critical) if pair else []
            base = rep.rows[inc].cost_per_case
            saving = 1 - cost / base if cost is not None and base else None
            entry |= {"broken": broken, "fixed": fixed, "critical": critical,
                      "shared": shared, "saving": saving,
                      "format_only": sum(cells[c]["kind"] == "format" for c in broken)}
            entry |= _verdict(entry)
        models.append(entry)
    candidates = [m for m in models if not m["current"]]
    health = _health(models)
    if health:  # nothing sound to compare with, so no model gets a verdict
        for m in candidates:
            m |= {"verdict": "unclear"}
    best = None if health else _best(candidates, w.priority)
    first_step = bool(w.request.tools)
    by_rule = tryout_of(project, run_id) if view.finalists is not None else Decision([])
    ended = view.finalists == () and bool(by_rule.finalists)  # by the user: some had got through
    headline, subline = _headline(best, models, first_step, len(out), w.priority, ended)
    deps = {d.id: d for d in rep.project.deployments}
    switch = None
    if best is not None and best["verdict"] != "not_yet":
        d = deps[best["id"]]
        language = language_of(w.sources)
        switch = {"name": best["name"], "model": d.model, "host": d.host,
                  "base_url": d.base_url, "key_env": d.api_key_env, "where": w.sources,
                  "language": language, "code": None}
        if d.base_url:
            r = w.request
            body = sent_request(project.root, view.trials[d.id]) or {
                **r.settings, **({"tools": r.tools} if r.tools else {}),
                **({"max_tokens": r.max_tokens} if r.max_tokens else {}), **d.params}
            switch["code"] = call_code(
                language, body | {"model": d.model}, base_url=d.base_url, key_env=d.api_key_env,
                roles=[*(["system"] if r.system else []), "user",
                       *(["assistant"] if r.prefill else [])])
    return {"run_id": run_id, "workload": view.workload_id, "description": w.description,
            "tests": [{"id": c.id, "tags": c.tags, "critical": c.critical, "input": c.input,
                       "expect": [e.model_dump(mode="json") for e in c.expect]}
                      for c in cases],
            "models": models, "grid": grid, "best": best["id"] if best else None,
            "headline": headline, "subline": subline, "offline": rep.offline,
            "health": health, "fidelity": _fidelity(w.request),
            "old_tests": _old_tests(view), "switch": switch,
            "tryout": list(view.tryout), "out": out, "priority": w.priority,
            # chosen by the user, not by the rules, so the page has to say so
            "brought_back": [{"id": d, "name": rep.names[d], "why": by_rule.out[d].why}
                             for d in view.finalists or () if d in by_rule.out],
            "next": _next(best, models, len(cases), first_step, bool(out), ended),
            "first_step": first_step,
            "speed_note": why_faster(best, next(m for m in models if m["current"]))
            if best is not None else None,
            "calls_per_month": per_day * 30 if per_day else None,
            "raw": str(project.root / "runs" / run_id / "raw")}


def _out(project: Project, rep: Report) -> list[dict]:
    """The models that went out in the tryout, best first, and why each did."""
    if rep.view.finalists is None:
        return []
    reasons = why_out(project, rep.view.run_id)
    path = project.root / "plans" / f"{rep.run.plan_id}.yaml"
    plan = load_plan(path) if path.exists() else None  # without it, its other tests can't be sent
    entries = []
    for d in rep.view.trials:
        if rep.view.went_out(d):
            why = reasons[d]
            calls, usd = rest_of(plan, d, with_current=not rep.view.finalists) if plan else (0, 0)
            entries.append({"id": d, "name": rep.names[d], "passed": rep.rows[d].passed,
                            "total": rep.rows[d].cases, "why": why.why, "test": why.test,
                            "rest_calls": calls, "rest_usd": usd})
    return sorted(entries, key=lambda e: -e["passed"])


def _next(best: dict | None, models: list[dict], n_tests: int,
          first_step: bool = False, tried: bool = False, ended: bool = False) -> dict:
    """The one most useful thing to do with the verdict. `action` is what the app offers for it:
    copy (the call to paste), grid (open a test) or models."""
    cur = next(m for m in models if m["current"])
    if best is None:
        if ended and not _health(models):
            return {"title": "Finish the test", "read": [], "action": "models",
                    "text": "Give a model the full test from the list above, or go back to Models "
                            "and pick others."}
        if len(models) == 1 and tried and not _health(models):
            return {"title": "Try other models", "read": [], "action": "models",
                    "text": "Read why each one went out first. If an expected answer is wrong, fix "
                            "that test. If not, go back to Models: the ones that fell short of "
                            f"{cur['name']} won't be suggested again."}
        if len(models) == 1 and not tried:
            return {"title": "Pick open models to compare", "read": [], "action": "models",
                    "text": f"Only {cur['name']} ran. Add one or more open models and run the "
                            "same tests."}
        return {"title": "Check the expected answers", "read": [], "action": "grid",
                "text": f"Read what {cur['name']} answered on the tests it failed. If its answer "
                        "is fine, the test is wrong: fix it and run again."}
    if best["verdict"] == "not_yet":
        return {"title": "Read the failed tests", "read": [], "action": "grid",
                "text": "If an expected answer is wrong, fix it and run again. If "
                        f"{best['name']} is wrong, stay on {cur['name']} for now and try "
                        "other open models."}
    if first_step:  # the tests saw one reply, and a wrong tool call can do real harm
        return {"title": f"Try {best['name']} on the first step", "read": best["broken"],
                "action": "copy",
                "text": "Later steps weren't tested, so don't switch the whole agent yet. Run it "
                        "with test data and tools that can't change anything real, and read the "
                        f"calls it makes. Keep {cur['name']} for your users."}
    doubt = (f"{_n(n_tests, 'test')} can show a problem, but can't rule one out."
             if n_tests < SMALL else "Move the rest once its answers hold up.")
    return {"title": f"Try this call on {best['name']}", "read": best["broken"], "action": "copy",
            "text": f"Send it a few percent of your real requests and keep {cur['name']} on the "
                    f"rest. {doubt}"}


def _n(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _verdict(m: dict) -> dict:
    """The verdict and its reasons, each a short sentence a person can check against the grid."""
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
        reasons.append(f"Misses {_n(len(m['shared']), 'critical test')} your model misses too"
                       if m.get("shared") else "No critical misses")
        verdict = "replace"
    elif not m["critical"] and m["errors"] == 0 and len(m["fixed"]) >= len(m["broken"]):
        reasons = ["As many tests right as your model"] + problems
        verdict = "close"
    else:
        reasons, verdict = problems, "not_yet"
    return {"verdict": verdict, "reasons": reasons, "why": "; ".join(reasons) + "."}


def _best(candidates: list[dict], priority: Priority = "cost") -> dict | None:
    """The best verdict, then what matters most, then the biggest saving. When none is ready, the
    most tests right."""
    return max(candidates, default=None, key=lambda m: (
        _rank(m["verdict"]), m["passed"] if m["verdict"] == "not_yet" else 0,
        -_matters(m, priority), m.get("saving") or 0))


def _matters(m: dict, priority: Priority) -> float:
    """How a model did on what matters most, as shown on the page. Lower is better."""
    if priority == "quality":
        return -m["passed"]
    value = m.get({"cost": "cost_per_call", "first_word": "first_word_ms",
                   "full_answer": "median_ms"}[priority])
    return math.inf if value is None else value


FIRST = {"cost": "costs the least", "first_word": "starts answering soonest",
         "full_answer": "answers fastest", "quality": "got the most right"}
SLOWER = {"first_word": "its first word comes later", "full_answer": "it takes longer to answer"}


def _aside(best: dict, models: list[dict], priority: Priority) -> str:
    """Why this match and not another, or that it is worse than yours at what matters most."""
    cur = next(m for m in models if m["current"])
    mine = _matters(best, priority)
    if priority in SLOWER and _matters(cur, priority) < mine < math.inf:
        return f" But {SLOWER[priority]} than yours does now."
    others = [m for m in models if m is not best and not m["current"] and _rank(m["verdict"])]
    if others and all(mine < _matters(m, priority) for m in others):
        return f" Of the {len(others) + 1} matches, it {FIRST[priority]}."
    return ""


def _rank(v: str) -> int:
    return {"replace": 2, "close": 1}.get(v, 0)


def _headline(best: dict | None, models: list[dict],
              first_step: bool = False, out: int = 0,
              priority: Priority = "cost", ended: bool = False) -> tuple[str, str]:
    """One short verdict sentence, and one line of detail under it."""
    if best is None:
        if ended and not _health(models):
            return ("No verdict yet.",
                    "You stopped after the tryout, so no open model took every test.")
        if len(models) == 1 and out and not _health(models):
            return (f"Keep {models[0]['name']}.",
                    f"None of the {out} open models got through the tryout.")
        if len(models) == 1 and not out:
            return "Only your current model ran.", "Add open models to compare."
        return "No verdict yet.", _health(models) or ""
    cur = next(m for m in models if m["current"])
    broken = len(best["broken"])
    mistakes = _n(broken, "new mistake")
    match = f"{best['name']} is a match{' for the first step' if first_step else ''}."
    both = f" Both miss {_n(len(best['shared']), 'critical test')}." if best.get("shared") else ""
    if best["verdict"] == "replace":
        return match, (f"It got everything right that {cur['name']} did.{both}"
                       + _aside(best, models, priority))
    if best["verdict"] == "close":
        score = "more tests right than" if best["passed"] > cur["passed"] \
            else "as many tests right as"
        return (match,
                f"It got {score} {cur['name']}, with {mistakes} to read first.{both}"
                + _aside(best, models, priority))
    if best["critical"]:
        why = f"missed {_n(len(best['critical']), 'critical test')}"
        if set(best["critical"]) <= set(best["broken"]):
            why += f" that {cur['name']} gets right"
    elif best["errors"]:
        why = f"gave no answer on {_n(best['errors'], 'call')}"
    else:
        why = f"made {mistakes}"
    return f"Keep {cur['name']}.", f"{best['name']} came closest, but {why}."


def _fidelity(r: RequestTemplate) -> str | None:
    """Say when the tests did not send exactly what the app sends."""
    left_out = "; ".join(r.not_copied)
    if r.copied is False:
        return ("The prompt in these tests was reconstructed, not read from your code, so the "
                f"results may not match your app. Not copied: {left_out or 'the prompt'}.")
    return f"These tests left out something your app sends: {left_out}." if left_out else None


def _old_tests(view: RunView) -> str | None:
    """Say when a run is too old to have kept its own tests, so its grades can still move."""
    if view.kept_tests:
        return None
    n = view.lost_tests
    gone = f" {_n(n, 'test')} it used {'is' if n == 1 else 'are'} gone, so not shown." if n else ""
    return ("This run is from before Observatory kept a copy of the tests, so it is graded against "
            f"today's tests.{gone}")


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
