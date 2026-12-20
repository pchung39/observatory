from pathlib import Path

import pytest

from observatory.adapters.base import Event
from observatory.store import Store
from observatory.summary import summarize
from observatory.trial import Bar, Price, Setup

MS = 1_000_000
BAR = Bar(parity_margin=0.05, cost_per_task_max=0.5, wall_clock_max=1.5)
PRICE = Price(input_per_mtok=1_000_000, output_per_mtok=0)  # $1 per prompt token


def events(text: str, total_ms: float, prompt_tokens: int) -> list[Event]:
    return [
        Event("sent", 0),
        Event("first_content", int(total_ms / 2 * MS)),
        Event("usage", int(total_ms * MS), {"prompt_tokens": prompt_tokens,
                                            "completion_tokens": 0}),
        Event("done", int(total_ms * MS), {"text": text, "finish_reason": "stop"}),
    ]


ERROR = [Event("sent", 0), Event("error", MS, {"message": "HTTP 500"})]


class Run:
    def __init__(self, tmp_path: Path, setups: list[Setup], baseline: str = "base") -> None:
        self.store = Store(tmp_path, "t")
        self.run_id = self.store.start_run(name="t", kind="request", bar=BAR, setups=setups,
                                           git_commit=None, baseline=baseline)
        self.prices = {s.id: s.price for s in setups}

    def add(self, setup_id: str, case_id: str, evs: list[Event], expect: str = "yes",
            warmup: bool = False, repeat: int = 1) -> None:
        self.store.record_attempt(run_id=self.run_id, setup_id=setup_id, case_id=case_id,
                                  repeat=repeat, warmup=warmup, events=evs, raw_request={},
                                  raw_response="", expect=expect, price=self.prices[setup_id])


def setup(sid: str, price: Price | None = PRICE) -> Setup:
    return Setup(id=sid, api="openai", base_url="u", model=f"model-{sid}", price=price)


def two_case_baseline(run: Run) -> None:
    run.add("base", "c1", events("yes", 1000, 10))
    run.add("base", "c2", events("yes", 1000, 10))


def test_stats_per_setup_exclude_warmups(tmp_path: Path) -> None:
    run = Run(tmp_path, [setup("base")])
    run.add("base", "c1", events("yes", 9999, 999), warmup=True)
    two_case_baseline(run)
    s = summarize(run.store, run.run_id)
    b = s.setups["base"]
    assert (b.n, b.ok, b.answered, b.passed, b.errors) == (2, 2, 2, 2, 0)
    assert b.pass_rate == 1.0
    assert b.median_total_ms == 1000
    assert b.cost_total == pytest.approx(20)
    assert b.cost_per_pass == pytest.approx(10)
    assert s.baseline_id == "base"
    assert s.n_cases == 2


def test_cheaper_equal_quality_is_shortlisted(tmp_path: Path) -> None:
    run = Run(tmp_path, [setup("base"), setup("cand")])
    two_case_baseline(run)
    run.add("cand", "c1", events("yes", 3000, 2))  # slower (3x) but 5x cheaper
    run.add("cand", "c2", events("yes", 3000, 2))
    s = summarize(run.store, run.run_id)
    d = s.decisions["cand"]
    assert d.status == "shortlisted"
    assert s.setups["cand"].cost_ratio == pytest.approx(0.2)
    assert s.setups["cand"].time_ratio == pytest.approx(3.0)
    assert "cost" in d.reason
    assert s.shortlist == ["cand"]


def test_below_parity_is_cut_with_reason(tmp_path: Path) -> None:
    run = Run(tmp_path, [setup("base"), setup("cand")])
    two_case_baseline(run)
    run.add("cand", "c1", events("yes", 100, 1))
    run.add("cand", "c2", events("no", 100, 1))
    d = summarize(run.store, run.run_id).decisions["cand"]
    assert d.status == "cut"
    assert "50%" in d.reason and "100%" in d.reason


def test_no_saving_is_cut(tmp_path: Path) -> None:
    run = Run(tmp_path, [setup("base"), setup("cand")])
    two_case_baseline(run)
    run.add("cand", "c1", events("yes", 2000, 10))  # same cost, 2x slower
    run.add("cand", "c2", events("yes", 2000, 10))
    d = summarize(run.store, run.run_id).decisions["cand"]
    assert d.status == "cut"
    assert "no saving" in d.reason


def test_candidate_errors_make_it_incomplete(tmp_path: Path) -> None:
    run = Run(tmp_path, [setup("base"), setup("cand")])
    two_case_baseline(run)
    run.add("cand", "c1", events("yes", 100, 1))
    run.add("cand", "c2", ERROR)
    d = summarize(run.store, run.run_id).decisions["cand"]
    assert d.status == "incomplete"
    assert "1 errored" in d.reason


def test_baseline_errors_withhold_the_shortlist(tmp_path: Path) -> None:
    run = Run(tmp_path, [setup("base"), setup("cand")])
    run.add("base", "c1", ERROR)
    run.add("base", "c2", events("yes", 1000, 10))
    run.add("cand", "c1", events("yes", 100, 1))
    run.add("cand", "c2", events("yes", 100, 1))
    s = summarize(run.store, run.run_id)
    assert s.incomplete
    assert s.shortlist == []
    assert "baseline" in s.headline.lower() and "incomplete" in s.headline.lower()


def test_unknown_price_cannot_meet_cost_bar(tmp_path: Path) -> None:
    run = Run(tmp_path, [setup("base"), setup("cand", price=None)])
    two_case_baseline(run)
    run.add("cand", "c1", events("yes", 2000, 1))  # 2x slower: misses the time bar too
    run.add("cand", "c2", events("yes", 2000, 1))
    s = summarize(run.store, run.run_id)
    assert s.setups["cand"].cost_ratio is None
    d = s.decisions["cand"]
    assert d.status == "cut"
    assert "cost unknown" in d.reason


def test_headline_names_shortlist_and_sample_size(tmp_path: Path) -> None:
    run = Run(tmp_path, [setup("base"), setup("cand")])
    two_case_baseline(run)
    run.add("cand", "c1", events("yes", 500, 1))
    run.add("cand", "c2", events("yes", 500, 1))
    s = summarize(run.store, run.run_id)
    assert "cand" in s.headline
    assert "2 cases" in s.headline


def test_no_comparisons_against_an_incomplete_baseline(tmp_path: Path) -> None:
    run = Run(tmp_path, [setup("base"), setup("cand")])
    run.add("base", "c1", ERROR)
    run.add("cand", "c1", events("yes", 100, 1))
    c = summarize(run.store, run.run_id).setups["cand"]
    assert (c.pass_gap, c.cost_ratio, c.time_ratio) == (None, None, None)


def test_time_ceiling_alone_is_not_a_saving(tmp_path: Path) -> None:
    # Same cost, 1.4x slower: within the 1.5x ceiling, but saves nothing.
    run = Run(tmp_path, [setup("base"), setup("cand")])
    two_case_baseline(run)
    run.add("cand", "c1", events("yes", 1400, 10))
    run.add("cand", "c2", events("yes", 1400, 10))
    d = summarize(run.store, run.run_id).decisions["cand"]
    assert d.status == "cut"
    assert "no saving" in d.reason


def test_faster_at_same_cost_is_shortlisted(tmp_path: Path) -> None:
    run = Run(tmp_path, [setup("base"), setup("cand")])
    two_case_baseline(run)
    run.add("cand", "c1", events("yes", 500, 10))
    run.add("cand", "c2", events("yes", 500, 10))
    d = summarize(run.store, run.run_id).decisions["cand"]
    assert d.status == "shortlisted"
    assert "faster" in d.reason


def test_cheap_but_over_time_ceiling_is_kept_and_says_so(tmp_path: Path) -> None:
    run = Run(tmp_path, [setup("base"), setup("cand")])
    two_case_baseline(run)
    run.add("cand", "c1", events("yes", 3000, 2))
    run.add("cand", "c2", events("yes", 3000, 2))
    d = summarize(run.store, run.run_id).decisions["cand"]
    assert d.status == "shortlisted"
    assert "misses the 1.5x time ceiling" in d.reason


def test_spread_across_repeats(tmp_path: Path) -> None:
    run = Run(tmp_path, [setup("base")])
    for r in (1, 2, 3):
        run.add("base", "c1", events("yes", 100, 1), repeat=r)
        run.add("base", "c2", events("yes" if r != 2 else "no", 100, 1), repeat=r)
    s = summarize(run.store, run.run_id)
    b = s.setups["base"]
    assert b.per_case == {"c1": (3, 3), "c2": (2, 3)}
    assert b.unstable_cases == ["c2"]
    assert b.pass_rate_by_repeat == {1: 1.0, 2: 0.5, 3: 1.0}
    assert b.pass_rate_range == (0.5, 1.0)
    assert s.repeats == 3
    assert s.case_ids == ["c1", "c2"]
    assert "2 cases x 3 repeats" in s.headline
