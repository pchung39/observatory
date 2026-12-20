"""Render the workload report (stage 0) as one offline HTML file (SPEC §11).

Everything shown comes from workload.analyze_workload(). Autoescaping is on:
prompts are the developer's own text and must never become markup.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

from observatory.areas import RepoMap
from observatory.report import _env
from observatory.workload import UNATTRIBUTED, Workload
from observatory.workload_trial import WorkloadTrial

TYPES = ("edit", "run", "explore", "other")
LENGTHS = ("short", "medium", "long")
PROMPT_CHARS = 140


def _short(text: str | None) -> str:
    if not text:
        return ""
    text = " ".join(text.split())
    return text if len(text) <= PROMPT_CHARS else text[: PROMPT_CHARS - 1] + "…"


def build_view(
    trial: WorkloadTrial, w: Workload, repo_map: RepoMap, include_prompts: bool = True
) -> dict:
    total = w.total_spend_usd
    areas = sorted(w.by_area.values(), key=lambda a: (-a.spend_usd, a.name))

    grid: dict[str, dict[str, list[float]]] = defaultdict(lambda: {t: [0, 0.0] for t in TYPES})
    lengths: dict[str, Counter[str]] = defaultdict(Counter)
    for s in w.sessions:
        grid[s.primary_area][s.type][0] += 1
        grid[s.primary_area][s.type][1] += s.spend_usd
        lengths[s.primary_area][s.length_bucket] += 1
        lengths["(all)"][s.length_bucket] += 1
    grid_rows = sorted(grid, key=lambda a: -sum(c[1] for c in grid[a].values()))
    length_rows = ["(all)"] + sorted((a for a in lengths if a != "(all)"),
                                     key=lambda a: -sum(lengths[a].values()))

    candidates = sorted(w.candidates.values(),
                        key=lambda c: -(c.saving_share if c.saving_share is not None else -9))
    cache_flagged = [c.setup_id for c in candidates if c.cache_priced_as_input]
    starts = sorted(s.started_at for s in w.sessions if s.started_at)

    sessions = sorted(w.sessions, key=lambda s: -s.spend_usd)
    return {
        "trial": trial,
        "w": w,
        "total": total,
        "areas": areas,
        "share": lambda v: (v / total) if total else None,
        "types": TYPES,
        "lengths_order": LENGTHS,
        "grid": grid,
        "grid_rows": grid_rows,
        "lengths": lengths,
        "length_rows": length_rows,
        "candidates": candidates,
        "cache_flagged": cache_flagged,
        "unpriced": trial.unpriced_candidates(),
        "prices": {s.id: s.price for s in trial.setups if s.price is not None},
        "sessions": sessions,
        "prompts": {s.session_id: _short(s.first_prompt) for s in sessions}
        if include_prompts else {},
        "include_prompts": include_prompts,
        "first": starts[0][:10] if starts else None,
        "last": starts[-1][:10] if starts else None,
        "sources": Counter(s.source for s in w.sessions),
        "unattributed": UNATTRIBUTED,
        "repo_map": repo_map,
        "generated": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
    }


def render_workload_report(
    trial: WorkloadTrial,
    w: Workload,
    repo_map: RepoMap,
    out: Path,
    include_prompts: bool = True,
) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    view = build_view(trial, w, repo_map, include_prompts)
    out.write_text(_env().get_template("workload.html.j2").render(**view))
    return out
