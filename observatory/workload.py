"""Stage 0: what the developer's captured work looks like, and what it costs.

No model runs. Inputs are the capture store, the repo map and prices.

- Spend is "API-equivalent": reported usage x the baseline's list price.
  Subscription users don't pay per token, so reports must say so.
- Savings per candidate are the same usage x the candidate's price, which
  only holds "if quality held". Tokenizers differ, so counts are approximate.
- A turn's cost goes to the area of the files it touched. Turns that touched
  nothing (text answers) inherit the session's primary area, and are counted
  as inherited so the guesswork is visible.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from observatory.areas import OUTSIDE, UNKNOWN, RepoMap
from observatory.capture import CapturedTurn, CaptureStore
from observatory.cost import cost_usd
from observatory.trial import Price

CROSS_CUTTING = "(cross-cutting)"
# Areas whose spend can't be credited to any one part of the repo.
UNATTRIBUTED = frozenset({OUTSIDE, UNKNOWN, CROSS_CUTTING})

EDIT_OPS = frozenset({"edit", "write"})
EDIT_TOOLS = frozenset({"Edit", "MultiEdit", "Write", "NotebookEdit"})
READ_TOOLS = frozenset({"Read", "Grep", "Glob"})

Length = Literal["short", "medium", "long"]
TaskType = Literal["edit", "run", "explore", "other"]


class Buckets(BaseModel):
    """Upper bounds, in main-thread API calls. Above `medium` is long."""

    model_config = ConfigDict(extra="forbid")
    short: int = Field(default=10, ge=1)
    medium: int = Field(default=40, ge=1)


class WorkloadConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    buckets: Buckets = Buckets()
    cross_cutting_share: float = Field(default=0.6, gt=0, le=1)
    min_sessions: int = Field(default=5, ge=1)


def length_bucket(main_turns: int, buckets: Buckets) -> Length:
    if main_turns <= buckets.short:
        return "short"
    if main_turns <= buckets.medium:
        return "medium"
    return "long"


def classify_type(tool_counts: dict[str, int]) -> tuple[TaskType, str]:
    """Task type from the main thread's tool calls, with the reason."""
    total = sum(tool_counts.values())
    edits = sum(n for t, n in tool_counts.items() if t in EDIT_TOOLS)
    if edits:
        used = ", ".join(sorted(t for t in tool_counts if t in EDIT_TOOLS))
        return "edit", f"changed files ({used}, {edits} calls)"
    bash = tool_counts.get("Bash", 0)
    if total and bash / total >= 0.5:
        return "run", f"mostly shell commands ({bash} of {total} tool calls were Bash)"
    reads = sum(n for t, n in tool_counts.items() if t in READ_TOOLS)
    if reads:
        return "explore", f"read or searched without editing ({reads} calls)"
    if total:
        return "other", f"{total} tool calls, none that read, edit or run"
    return "other", "no tool calls"


@dataclass
class SessionProfile:
    session_id: str
    started_at: str | None
    first_prompt: str | None
    source: str
    main_turns: int
    sidechain_turns: int
    length_bucket: Length
    type: TaskType
    type_reason: str
    primary_area: str
    cross_cutting: bool
    area_breakdown: dict[str, dict[str, int]]
    spend_usd: float
    unpriced_turns: int


@dataclass
class AreaUsage:
    name: str
    turns: int = 0
    inherited_turns: int = 0
    sessions: int = 0  # sessions with this as their primary area
    spend_usd: float = 0.0
    has_tests: bool = False
    risk: str | None = None


@dataclass
class CandidateEstimate:
    setup_id: str
    cost_usd: float = 0.0
    by_area: dict[str, float] = field(default_factory=dict)
    saving_usd: float = 0.0
    saving_share: float | None = None  # None when baseline spend is 0
    # True when the candidate has no cache-read price, so cached input was
    # billed at its full input rate. Agent workloads are mostly cache reads,
    # so this assumption can swing the estimate more than anything else.
    cache_priced_as_input: bool = False


@dataclass
class Segment:
    area: str
    type: TaskType
    length: Length
    sessions: int = 0
    turns: int = 0
    spend_usd: float = 0.0
    testable: bool = False  # enough sessions to test separately


@dataclass
class Outlook:
    """Shares of baseline spend. They sum to 1 when there is spend."""

    tested_low_risk_share: float | None
    risk_share: float | None
    untested_share: float | None
    unattributed_share: float | None


@dataclass
class Workload:
    sessions: list[SessionProfile]
    by_area: dict[str, AreaUsage]
    segments: list[Segment]
    candidates: dict[str, CandidateEstimate]
    outlook: Outlook
    total_spend_usd: float
    total_turns: int
    unpriced_turns: int
    excluded_other_repos: int
    tokens: dict[str, int]
    cache_read_share: float | None  # cache reads / all input tokens


def _turn_area(t: CapturedTurn, m: RepoMap) -> str | None:
    """Most-touched area; in-repo areas win over outside/unknown paths."""
    areas = Counter(m.area_of(p.path) for p in t.paths_touched)
    if not areas:
        return None
    inside = Counter({a: n for a, n in areas.items() if a not in UNATTRIBUTED})
    return (inside or areas).most_common(1)[0][0]


def _primary_area(
    breakdown: dict[str, dict[str, int]], share: float
) -> tuple[str, bool]:
    for kind in ("edits", "reads"):
        counts = {a: c[kind] for a, c in breakdown.items() if c[kind] and a not in UNATTRIBUTED}
        total = sum(counts.values())
        if total:
            top, n = max(counts.items(), key=lambda kv: kv[1])
            return (top, False) if n / total >= share else (CROSS_CUTTING, True)
    return UNKNOWN, False


def _add_tokens(tokens: Counter[str], usage: dict) -> None:
    tokens["input"] += int(usage.get("input_tokens", usage.get("prompt_tokens")) or 0)
    tokens["cache_read"] += int(usage.get("cache_read_input_tokens") or 0)
    tokens["cache_write"] += int(usage.get("cache_creation_input_tokens") or 0)
    tokens["output"] += int(usage.get("output_tokens", usage.get("completion_tokens")) or 0)


def analyze_workload(
    store: CaptureStore,
    repo_map: RepoMap,
    baseline_price: Price,
    candidates: dict[str, Price] | None = None,
    config: WorkloadConfig | None = None,
    since: str | None = None,
    source: str | None = None,
) -> Workload:
    """`source`: None or "captures" for everything, else an exact capture source
    such as "import:claude-code" or "proxy"."""
    config = config or WorkloadConfig()
    candidates = candidates or {}
    profiles: list[SessionProfile] = []
    by_area: dict[str, AreaUsage] = {}
    seg: dict[tuple[str, TaskType, Length], Segment] = {}
    est = {cid: CandidateEstimate(cid) for cid in candidates}
    tokens: Counter[str] = Counter()
    excluded = unpriced_total = total_turns = 0
    total = 0.0

    def area_usage(name: str) -> AreaUsage:
        if name not in by_area:
            info = repo_map.areas.get(name)
            by_area[name] = AreaUsage(
                name=name,
                has_tests=bool(info and info.has_tests),
                risk=info.risk if info else None,
            )
        return by_area[name]

    for s in store.list_sessions(since=since):
        if source not in (None, "captures") and s.source != source:
            continue
        if not s.cwd or repo_map.area_of(s.cwd) == OUTSIDE:
            excluded += 1
            continue
        turns = store.turns(s.session_id)
        main = [t for t in turns if not t.is_sidechain]

        breakdown: dict[str, dict[str, int]] = {}
        for t in turns:
            for p in t.paths_touched:
                c = breakdown.setdefault(repo_map.area_of(p.path), {"edits": 0, "reads": 0})
                c["edits" if p.op in EDIT_OPS else "reads"] += 1
        primary, cross = _primary_area(breakdown, config.cross_cutting_share)
        tools = Counter(
            c["name"] for t in main for c in (t.action or {}).get("calls", []) if c.get("name")
        )
        kind, reason = classify_type(tools)
        length = length_bucket(len(main), config.buckets)

        spend = 0.0
        unpriced = 0
        for t in turns:
            area = _turn_area(t, repo_map)
            inherited = area is None
            a = area_usage(primary if inherited else area)
            a.turns += 1
            a.inherited_turns += inherited
            cost = cost_usd(t.usage, baseline_price)
            if cost is None:
                unpriced += 1
                continue
            _add_tokens(tokens, t.usage or {})
            a.spend_usd += cost
            spend += cost
            for cid, price in candidates.items():
                c = cost_usd(t.usage, price) or 0.0
                est[cid].cost_usd += c
                est[cid].by_area[a.name] = est[cid].by_area.get(a.name, 0.0) + c

        area_usage(primary).sessions += 1
        sg = seg.setdefault((primary, kind, length), Segment(primary, kind, length))
        sg.sessions += 1
        sg.turns += len(turns)
        sg.spend_usd += spend

        total += spend
        total_turns += len(turns)
        unpriced_total += unpriced
        profiles.append(
            SessionProfile(
                session_id=s.session_id,
                started_at=s.started_at,
                first_prompt=s.first_prompt,
                source=s.source,
                main_turns=len(main),
                sidechain_turns=len(turns) - len(main),
                length_bucket=length,
                type=kind,
                type_reason=reason,
                primary_area=primary,
                cross_cutting=cross,
                area_breakdown=breakdown,
                spend_usd=spend,
                unpriced_turns=unpriced,
            )
        )

    all_input = tokens["input"] + tokens["cache_read"] + tokens["cache_write"]
    for cid, e in est.items():
        e.saving_usd = total - e.cost_usd
        e.saving_share = e.saving_usd / total if total else None
        price = candidates[cid]
        # Falling back to the input rate only distorts the estimate if that rate is > 0.
        e.cache_priced_as_input = (
            price.cache_read_per_mtok is None
            and price.input_per_mtok > 0
            and tokens["cache_read"] > 0
        )
    for sg in seg.values():
        sg.testable = sg.sessions >= config.min_sessions

    return Workload(
        sessions=profiles,
        by_area=by_area,
        segments=sorted(seg.values(), key=lambda s: (-s.spend_usd, s.area, s.type, s.length)),
        candidates=est,
        outlook=_outlook(by_area, total),
        total_spend_usd=total,
        total_turns=total_turns,
        unpriced_turns=unpriced_total,
        excluded_other_repos=excluded,
        tokens=dict(tokens),
        cache_read_share=tokens["cache_read"] / all_input if all_input else None,
    )


def _outlook(by_area: dict[str, AreaUsage], total: float) -> Outlook:
    if not total:
        return Outlook(None, None, None, None)
    tested = risk = untested = unattributed = 0.0
    for a in by_area.values():
        if a.name in UNATTRIBUTED:
            unattributed += a.spend_usd
        elif a.risk:
            risk += a.spend_usd
        elif a.has_tests:
            tested += a.spend_usd
        else:
            untested += a.spend_usd
    return Outlook(tested / total, risk / total, untested / total, unattributed / total)
