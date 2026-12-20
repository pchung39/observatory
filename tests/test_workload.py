import subprocess
from pathlib import Path

import pytest

from observatory.areas import ROOT, AreaDef, AreasConfig, build_repo_map
from observatory.capture import CapturedSession, CapturedTurn, CaptureStore, PathTouch
from observatory.trial import Price
from observatory.workload import (
    Buckets,
    WorkloadConfig,
    analyze_workload,
    classify_type,
    length_bucket,
)

BASE = Price(input_per_mtok=4, output_per_mtok=20, cache_read_per_mtok=0.4, cache_write_per_mtok=5)
CHEAP = Price(input_per_mtok=0.5, output_per_mtok=1)
FREE = Price(input_per_mtok=0, output_per_mtok=0)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    for f in ["api/routes.py", "api/models.py", "ui/app.ts", "billing/charge.py",
              "tests/test_routes.py", "README.md"]:
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        (root / f).write_text("x\n")
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True)
    return root


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> CaptureStore:
    monkeypatch.setenv("OBSERVATORY_HOME", str(tmp_path / "home"))
    return CaptureStore()


USAGE = {"input_tokens": 1_000_000, "output_tokens": 100_000}  # $4 + $2 at BASE


def turn(sid: str, i: int, calls: list[tuple[str, str | None, str]] | None = None,
         usage: dict | None = USAGE, sidechain: bool = False) -> CapturedTurn:
    """calls: (tool, path, op)."""
    calls = calls or []
    return CapturedTurn(
        turn_id=f"{sid}:{i}:{int(sidechain)}",
        session_id=sid,
        index=i,
        replayable=False,
        is_sidechain=sidechain,
        model="claude-opus-5-5",
        action={"type": "tool_call" if calls else "text",
                "calls": [{"name": n, "arguments": {}} for n, _, _ in calls]},
        usage=usage,
        paths_touched=[PathTouch(p, op) for _, p, op in calls if p],
    )


def add(store: CaptureStore, sid: str, cwd: str, turns: list[CapturedTurn],
        started: str = "2026-12-18T10:00:00.000Z") -> None:
    store.save_session(
        CapturedSession(session_id=sid, source="import:claude-code", repo_state="approximate",
                        cwd=cwd, started_at=started, first_prompt="do it"),
        turns,
    )


def edit(path: str) -> tuple[str, str, str]:
    return ("Edit", path, "edit")


def read(path: str) -> tuple[str, str, str]:
    return ("Read", path, "read")


def bash(path: str | None = None) -> tuple[str, str | None, str]:
    return ("Bash", path, "bash")


def analyze(store, repo, **kw):
    cfg = kw.pop("config", WorkloadConfig())
    areas = kw.pop("areas", AreasConfig(define=[AreaDef(name="billing", paths=["billing/**"],
                                                        risk="high")]))
    return analyze_workload(store, build_repo_map(repo, areas), BASE,
                            candidates=kw.pop("candidates", {"cheap": CHEAP, "laptop": FREE}),
                            config=cfg, **kw)


def test_length_buckets() -> None:
    b = Buckets()
    assert [length_bucket(n, b) for n in (1, 10, 11, 40, 41)] == [
        "short", "short", "medium", "medium", "long"]


def test_classify_type() -> None:
    assert classify_type({"Edit": 1, "Read": 5})[0] == "edit"
    assert classify_type({"Write": 1})[0] == "edit"
    assert classify_type({"Bash": 3, "Read": 2})[0] == "run"
    assert classify_type({"Bash": 1, "Read": 3})[0] == "explore"
    assert classify_type({"Grep": 2})[0] == "explore"
    assert classify_type({})[0] == "other"
    kind, reason = classify_type({"Edit": 2, "Read": 1})
    assert "Edit" in reason


def test_session_profile(store, repo) -> None:
    r = str(repo)
    add(store, "s1", r, [
        turn("s1", 0, [read(f"{r}/api/routes.py")]),
        turn("s1", 1, [edit(f"{r}/api/routes.py")]),
        turn("s1", 2, [edit(f"{r}/api/models.py")]),
        turn("s1", 3),  # text only: inherits the session's primary area
        turn("s1", 0, [read(f"{r}/ui/app.ts")], sidechain=True),
    ])
    w = analyze(store, repo)
    (p,) = w.sessions
    assert p.main_turns == 4
    assert p.sidechain_turns == 1
    assert p.length_bucket == "short"
    assert p.type == "edit"
    assert p.primary_area == "api"
    assert not p.cross_cutting
    assert p.area_breakdown["api"] == {"edits": 2, "reads": 1}
    assert p.area_breakdown["ui"] == {"edits": 0, "reads": 1}
    assert p.spend_usd == pytest.approx(5 * 6.0)


def test_cross_cutting_when_no_clear_majority(store, repo) -> None:
    r = str(repo)
    add(store, "s1", r, [
        turn("s1", 0, [edit(f"{r}/api/routes.py")]),
        turn("s1", 1, [edit(f"{r}/ui/app.ts")]),
    ])
    (p,) = analyze(store, repo).sessions
    assert p.cross_cutting
    assert p.primary_area == "(cross-cutting)"


def test_primary_area_falls_back_to_reads(store, repo) -> None:
    r = str(repo)
    add(store, "s1", r, [turn("s1", 0, [read(f"{r}/ui/app.ts")]), turn("s1", 1, [bash()])])
    (p,) = analyze(store, repo).sessions
    assert p.primary_area == "ui"


def test_spend_by_turn_area(store, repo) -> None:
    r = str(repo)
    add(store, "s1", r, [
        turn("s1", 0, [edit(f"{r}/api/routes.py")]),
        turn("s1", 1, [edit(f"{r}/api/models.py")]),
        turn("s1", 2, [edit(f"{r}/billing/charge.py")]),
        turn("s1", 3),  # no paths -> session primary area (api)
    ])
    w = analyze(store, repo)
    assert w.by_area["api"].spend_usd == pytest.approx(18.0)
    assert w.by_area["api"].turns == 3
    assert w.by_area["api"].inherited_turns == 1
    assert w.by_area["billing"].spend_usd == pytest.approx(6.0)
    assert w.by_area["billing"].risk == "high"
    assert w.by_area["api"].has_tests
    assert w.total_spend_usd == pytest.approx(24.0)


def test_candidate_savings(store, repo) -> None:
    r = str(repo)
    add(store, "s1", r, [turn("s1", 0, [edit(f"{r}/api/routes.py")])])
    w = analyze(store, repo)
    cheap = w.candidates["cheap"]
    assert cheap.cost_usd == pytest.approx(0.5 + 0.1)
    assert cheap.saving_usd == pytest.approx(6.0 - 0.6)
    assert cheap.saving_share == pytest.approx(0.9)
    assert cheap.by_area["api"] == pytest.approx(0.6)
    assert w.candidates["laptop"].saving_share == pytest.approx(1.0)


def test_unknown_usage_is_not_free(store, repo) -> None:
    r = str(repo)
    add(store, "s1", r, [
        turn("s1", 0, [edit(f"{r}/api/routes.py")]),
        turn("s1", 1, [edit(f"{r}/api/routes.py")], usage=None),
    ])
    w = analyze(store, repo)
    assert w.total_spend_usd == pytest.approx(6.0)
    assert w.unpriced_turns == 1


def test_sessions_from_other_repos_are_excluded(store, repo, tmp_path) -> None:
    r = str(repo)
    add(store, "mine", r, [turn("mine", 0, [edit(f"{r}/api/routes.py")])])
    add(store, "sub", f"{r}/api", [turn("sub", 0, [edit(f"{r}/api/routes.py")])])
    add(store, "other", str(tmp_path / "elsewhere"), [turn("other", 0)])
    add(store, "nocwd", "", [turn("nocwd", 0)])
    w = analyze(store, repo)
    assert {s.session_id for s in w.sessions} == {"mine", "sub"}
    assert w.excluded_other_repos == 2


def test_since_filter(store, repo) -> None:
    r = str(repo)
    add(store, "old", r, [turn("old", 0)], started="2026-11-01T00:00:00.000Z")
    add(store, "new", r, [turn("new", 0)], started="2026-12-18T00:00:00.000Z")
    w = analyze(store, repo, since="2026-12-01T00:00:00.000Z")
    assert [s.session_id for s in w.sessions] == ["new"]


def test_segments_and_min_evidence(store, repo) -> None:
    r = str(repo)
    for i in range(3):
        add(store, f"a{i}", r, [turn(f"a{i}", 0, [edit(f"{r}/api/routes.py")])])
    add(store, "u", r, [turn("u", 0, [read(f"{r}/ui/app.ts")])])
    cfg = WorkloadConfig(min_sessions=3)
    w = analyze(store, repo, config=cfg)
    seg = {(s.area, s.type, s.length): s for s in w.segments}
    assert seg[("api", "edit", "short")].sessions == 3
    assert seg[("api", "edit", "short")].testable
    assert not seg[("ui", "explore", "short")].testable
    assert w.segments[0].area == "api"  # largest spend first


def test_outlook_shares(store, repo) -> None:
    r = str(repo)
    add(store, "s1", r, [
        turn("s1", 0, [edit(f"{r}/api/routes.py")]),        # tested, not risky
        turn("s1", 1, [edit(f"{r}/api/models.py")]),        # tested, not risky
        turn("s1", 2, [edit(f"{r}/billing/charge.py")]),    # risky
        turn("s1", 3, [edit(f"{r}/ui/app.ts")]),            # untested
        turn("s1", 4, [bash("/etc/hosts")]),                # outside repo
    ])
    o = analyze(store, repo).outlook
    assert o.tested_low_risk_share == pytest.approx(2 / 5)
    assert o.risk_share == pytest.approx(1 / 5)
    assert o.untested_share == pytest.approx(1 / 5)
    assert o.unattributed_share == pytest.approx(1 / 5)


def test_root_files_area(store, repo) -> None:
    r = str(repo)
    add(store, "s1", r, [turn("s1", 0, [edit(f"{r}/README.md")])])
    assert ROOT in analyze(store, repo).by_area


def test_empty_workload(store, repo) -> None:
    w = analyze(store, repo)
    assert w.sessions == []
    assert w.total_spend_usd == 0
    assert w.candidates["cheap"].saving_share is None


def test_cache_priced_at_input_rate_is_flagged(store, repo) -> None:
    r = str(repo)
    cached = {"input_tokens": 0, "cache_read_input_tokens": 1_000_000, "output_tokens": 0}
    add(store, "s1", r, [turn("s1", 0, [edit(f"{r}/api/routes.py")], usage=cached)])
    with_cache = Price(input_per_mtok=0.6, output_per_mtok=2.4, cache_read_per_mtok=0.06)
    w = analyze(store, repo, candidates={"no-cache-price": CHEAP, "with-cache": with_cache})
    assert w.cache_read_share == pytest.approx(1.0)
    assert w.candidates["no-cache-price"].cache_priced_as_input
    assert not w.candidates["with-cache"].cache_priced_as_input
    assert w.candidates["with-cache"].cost_usd == pytest.approx(0.06)


def test_free_candidate_is_not_flagged_for_cache_price(store, repo) -> None:
    r = str(repo)
    cached = {"input_tokens": 0, "cache_read_input_tokens": 1_000_000, "output_tokens": 0}
    add(store, "s1", r, [turn("s1", 0, [edit(f"{r}/api/routes.py")], usage=cached)])
    w = analyze(store, repo, candidates={"laptop": FREE})
    assert not w.candidates["laptop"].cache_priced_as_input
