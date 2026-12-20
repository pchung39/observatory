"""Summarize one run: per-setup stats and the screen shortlist.

Shortlist rule (screen stage): a candidate makes it when its pass rate is
within `parity_margin` of the baseline's AND it saves something real: it meets
the cost bar, or its median time is faster than the baseline's. The time bar
(wall_clock_max) is a ceiling, not a saving, so it is reported but never by
itself earns a place. Errored attempts make a setup incomplete rather than cut; errors
on the baseline withhold the shortlist entirely (SPEC §5, "Incomplete").

The CLI summary and the HTML report both read from here, so they can't disagree.
"""

from __future__ import annotations

import json
import statistics
from dataclasses import dataclass, field
from typing import Any, Literal

from observatory.store import Store
from observatory.trial import Bar


@dataclass(frozen=True)
class AttemptRow:
    id: int
    setup_id: str
    case_id: str
    repeat: int
    status: str
    error: str | None
    text: str | None
    finish_reason: str | None
    first_content_ms: float | None
    total_ms: float | None
    prompt_tokens: int | None
    completion_tokens: int | None
    cost_usd: float | None
    passed: bool | None
    grade_method: str | None
    grade_reason: str | None
    leaked_reasoning: bool
    raw_path: str

    @property
    def answered(self) -> bool:
        return self.status == "ok" and bool((self.text or "").strip())


@dataclass
class SetupStats:
    id: str
    api: str
    base_url: str
    model: str
    params: dict[str, Any]
    price: dict[str, Any] | None
    attempts: list[AttemptRow] = field(default_factory=list)
    # filled in by summarize() once the baseline is known
    pass_gap: float | None = None
    cost_ratio: float | None = None
    time_ratio: float | None = None

    @property
    def n(self) -> int:
        return len(self.attempts)

    @property
    def ok(self) -> int:
        return sum(a.status == "ok" for a in self.attempts)

    @property
    def errors(self) -> int:
        return self.n - self.ok

    @property
    def answered(self) -> int:
        return sum(a.answered for a in self.attempts)

    @property
    def passed(self) -> int:
        return sum(bool(a.passed) for a in self.attempts)

    @property
    def pass_rate(self) -> float | None:
        return self.passed / self.n if self.n else None

    def _median(self, attr: str) -> float | None:
        vals = [getattr(a, attr) for a in self.attempts if a.answered]
        vals = [v for v in vals if v is not None]
        return statistics.median(vals) if vals else None

    @property
    def median_first_ms(self) -> float | None:
        return self._median("first_content_ms")

    @property
    def median_total_ms(self) -> float | None:
        return self._median("total_ms")

    @property
    def per_case(self) -> dict[str, tuple[int, int]]:
        """case_id -> (passed, attempts) across repeats."""
        out: dict[str, tuple[int, int]] = {}
        for a in self.attempts:
            p, n = out.get(a.case_id, (0, 0))
            out[a.case_id] = (p + bool(a.passed), n + 1)
        return out

    @property
    def unstable_cases(self) -> list[str]:
        """Cases that passed on some repeats and failed on others."""
        return [c for c, (p, n) in self.per_case.items() if 0 < p < n]

    @property
    def pass_rate_by_repeat(self) -> dict[int, float]:
        tally: dict[int, list[int]] = {}
        for a in self.attempts:
            tally.setdefault(a.repeat, []).append(bool(a.passed))
        return {r: sum(v) / len(v) for r, v in sorted(tally.items())}

    @property
    def pass_rate_range(self) -> tuple[float, float] | None:
        rates = list(self.pass_rate_by_repeat.values())
        return (min(rates), max(rates)) if rates else None

    @property
    def cost_total(self) -> float | None:
        known = [a.cost_usd for a in self.attempts if a.cost_usd is not None]
        return sum(known) if known else None

    @property
    def cost_per_pass(self) -> float | None:
        """Cost per finished (passed) case: failures still cost money."""
        total = self.cost_total
        if total is None or self.passed == 0:
            return None
        return total / self.passed


Status = Literal["baseline", "shortlisted", "cut", "incomplete"]


@dataclass(frozen=True)
class Decision:
    status: Status
    reason: str


@dataclass
class RunSummary:
    run_id: str
    name: str
    created_at: str
    git_commit: str | None
    bar: Bar
    baseline_id: str
    setups: dict[str, SetupStats]
    decisions: dict[str, Decision]
    n_cases: int
    case_ids: list[str]
    repeats: int
    settings: dict[str, Any]
    headline: str
    incomplete: bool

    @property
    def shortlist(self) -> list[str]:
        return [sid for sid, d in self.decisions.items() if d.status == "shortlisted"]


def _pct(x: float | None) -> str:
    return "-" if x is None else f"{x * 100:.0f}%"


def _ratio(x: float | None) -> str:
    return "unknown" if x is None else f"{x:.2f}x"


def _decide(c: SetupStats, b: SetupStats, bar: Bar) -> Decision:
    if c.errors:
        return Decision("incomplete", f"{c.errors} errored attempt(s); fix and rerun before "
                                      "judging it")
    quality = (c.pass_rate or 0) >= (b.pass_rate or 0) - bar.parity_margin
    if not quality:
        return Decision("cut", f"below parity: pass rate {_pct(c.pass_rate)} vs baseline "
                               f"{_pct(b.pass_rate)} (margin {bar.parity_margin * 100:.0f} pts)")
    cost_ok = c.cost_ratio is not None and c.cost_ratio <= bar.cost_per_task_max
    faster = c.time_ratio is not None and c.time_ratio < 1.0
    within_ceiling = c.time_ratio is not None and c.time_ratio <= bar.wall_clock_max
    cost_txt = ("cost unknown (no price set)" if c.cost_ratio is None and c.price is None
                else f"cost {_ratio(c.cost_ratio)} "
                     f"{'meets' if cost_ok else 'misses'} the {bar.cost_per_task_max}x bar")
    time_txt = (f"time {_ratio(c.time_ratio)} "
                f"{'(faster) ' if faster else ''}"
                f"{'within' if within_ceiling else 'misses'} the {bar.wall_clock_max}x "
                "time ceiling")
    detail = (f"pass rate {_pct(c.pass_rate)} vs baseline {_pct(b.pass_rate)}; "
              f"{cost_txt}; {time_txt}")
    if cost_ok or faster:
        return Decision("shortlisted", detail)
    return Decision("cut", f"comparable quality but no saving: {detail}")


def _load_attempts(store: Store, run_id: str) -> list[AttemptRow]:
    rows = store.conn.execute(
        "select a.id, a.setup_id, a.case_id, a.repeat, a.status, a.error, m.text,"
        " m.finish_reason, m.first_content_ms, m.total_ms, m.prompt_tokens,"
        " m.completion_tokens, m.cost_usd, g.passed, g.method, g.reason,"
        " g.leaked_reasoning, a.raw_path"
        " from attempt a join metrics m on m.attempt_id = a.id"
        " left join grade g on g.attempt_id = a.id"
        " where a.run_id = ? and a.warmup = 0 order by a.id", (run_id,)).fetchall()
    out = []
    for r in rows:
        vals = list(r)
        vals[13] = None if r[13] is None else bool(r[13])
        vals[16] = bool(r[16])
        out.append(AttemptRow(*vals))
    return out


def summarize(store: Store, run_id: str) -> RunSummary:
    run = store.conn.execute("select * from trial_run where run_id = ?", (run_id,)).fetchone()
    if run is None:
        raise KeyError(f"no run {run_id!r}")
    bar = Bar.model_validate_json(run["bar"])

    setups: dict[str, SetupStats] = {}
    for s in store.conn.execute("select * from setup where run_id = ? order by rowid",
                                (run_id,)):
        setups[s["id"]] = SetupStats(
            id=s["id"], api=s["api"], base_url=s["base_url"], model=s["model"],
            params=json.loads(s["params"] or "{}"),
            price=json.loads(s["price"]) if s["price"] else None)
    for a in _load_attempts(store, run_id):
        setups[a.setup_id].attempts.append(a)

    baseline_id = run["baseline"] or next(iter(setups))
    base = setups[baseline_id]
    case_ids = list(dict.fromkeys(sorted(a.case_id for s in setups.values()
                                         for a in s.attempts)))
    n_cases = len(case_ids)
    settings = json.loads(run["settings"]) if run["settings"] else {}
    repeats = int(settings.get("repeats") or max(
        (a.repeat for s in setups.values() for a in s.attempts), default=1))

    decisions: dict[str, Decision] = {baseline_id: Decision("baseline", "your current setup")}
    incomplete = base.errors > 0
    for sid, c in setups.items():
        if sid == baseline_id:
            continue
        if incomplete:  # no ratios against a baseline that didn't finish
            decisions[sid] = Decision("incomplete", "baseline incomplete; nothing to compare to")
            continue
        if c.pass_rate is not None and base.pass_rate is not None:
            c.pass_gap = c.pass_rate - base.pass_rate
        if c.cost_per_pass is not None and base.cost_per_pass:
            c.cost_ratio = c.cost_per_pass / base.cost_per_pass
        if c.median_total_ms is not None and base.median_total_ms:
            c.time_ratio = c.median_total_ms / base.median_total_ms
        decisions[sid] = _decide(c, base, bar)

    sample = f"on these {n_cases} cases" + (f" x {repeats} repeats" if repeats > 1 else "")
    if incomplete:
        headline = (f"Incomplete: the baseline ({baseline_id}) had {base.errors} errored "
                    f"attempt(s), so no shortlist yet. Fix that and rerun.")
    elif len(setups) == 1:
        headline = f"Only the baseline ran ({sample}). Add a candidate setup to compare."
    else:
        short = [sid for sid, d in decisions.items() if d.status == "shortlisted"]
        headline = (f"Shortlist for a parity test: {', '.join(short)} ({sample})." if short
                    else f"No setup made the shortlist {sample}.")
        pending = [sid for sid, d in decisions.items() if d.status == "incomplete"]
        if pending:
            headline += f" Incomplete: {', '.join(pending)}."

    return RunSummary(run_id=run_id, name=run["name"], created_at=run["created_at"],
                      git_commit=run["git_commit"], bar=bar, baseline_id=baseline_id,
                      setups=setups, decisions=decisions, n_cases=n_cases,
                      case_ids=case_ids, repeats=repeats, settings=settings,
                      headline=headline, incomplete=incomplete)
