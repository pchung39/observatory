from observatory.contracts import Acceptance
from observatory.decisions.disposition import decide
from observatory.decisions.measures import DeploymentMeasures, Requirement, RunMeasures

A = Acceptance(min_quality=0.95, max_loss=0.02, max_critical_rate=0.05, max_p95_ms=3000,
               goal="cost", min_improvement=0.2)
NAMES = {"inc": "Current", "a": "Model A", "b": "Model B", "hybrid:r": "rule r"}


def dm(name: str, states: dict[str, str] | None = None, cost: float = 0.001,
       errors: int = 0, unstable: list[str] | None = None, needed: int | None = None,
       goal: float = 0.5, leans: dict[str, str] | None = None) -> DeploymentMeasures:
    states = {"quality": "meets", "loss": "meets", "critical": "meets", "latency": "meets",
              "goal": "meets", **(states or {})}
    leans = leans or {}
    reqs = [Requirement(n, s, goal if n == "goal" else 1.0, 0.0, None, f"{n} detail",
                        needed if s == "uncertain" else None,
                        lean=leans.get(n, "meets") if s == "uncertain" else None)
            for n, s in states.items()]
    return DeploymentMeasures(name, 100, 100 - errors, 99, errors, unstable or [], cost,
                              cost, 900.0, 100, requirements=reqs)


def run(finalists, hybrids=None) -> RunMeasures:
    return RunMeasures("v", "w", A, dm("inc"), {m.deployment_id: m for m in finalists},
                       {m.deployment_id.split(":")[1]: m for m in hybrids or []})


def test_pilot_open_weights_when_a_finalist_meets_everything() -> None:
    r = decide(run([dm("a", goal=0.9), dm("b", {"critical": "fails"})]), names=NAMES)
    assert r.disposition == "pilot_open_weights" and r.best == "a" and r.runner_up == "b"
    assert "Model A" in r.headline
    assert any("critical" in x for x in r.rejections["b"])


def test_the_goal_picks_between_finalists_that_both_meet() -> None:
    r = decide(run([dm("a", goal=0.3), dm("b", goal=0.8)]), names=NAMES)
    assert r.best == "b" and r.runner_up == "a"


def test_pilot_a_hybrid_when_only_a_rule_meets_everything() -> None:
    r = decide(run([dm("a", {"critical": "fails"})], [dm("hybrid:r")]), names=NAMES)
    assert r.disposition == "pilot_hybrid" and r.best == "hybrid:r"


def test_insufficient_when_nothing_fails_but_something_is_uncertain() -> None:
    r = decide(run([dm("a", {"quality": "uncertain", "critical": "uncertain"}, needed=73)]),
               names=NAMES)
    assert r.disposition == "insufficient_evidence" and r.best == "a"
    assert any("73" in x for x in r.would_change)


def test_keep_the_current_model_when_every_option_fails() -> None:
    r = decide(run([dm("a", {"critical": "fails"}), dm("b", {"goal": "fails"})]), names=NAMES)
    assert r.disposition == "keep_current"
    assert "Current" in r.headline and set(r.rejections) == {"a", "b"}


def test_a_spent_holdout_blocks_a_pilot() -> None:
    r = decide(run([dm("a")]), names=NAMES, holdout_spent=["a changed since holdout run v0"])
    assert r.disposition == "insufficient_evidence"
    assert any("fresh holdout" in x for x in r.would_change)


def test_too_many_errors_make_a_finalist_unjudgeable() -> None:
    r = decide(run([dm("a", errors=20)]), names=NAMES)
    assert r.disposition == "insufficient_evidence"
    assert any("infrastructure errors" in x for x in r.reasons)


def test_unstable_repeats_make_a_finalist_unjudgeable() -> None:
    r = decide(run([dm("a", unstable=["c1"])]), names=NAMES)
    assert r.disposition == "insufficient_evidence"


def test_an_apparent_winner_with_weak_evidence_is_not_piloted() -> None:
    weak = dm("a", {"quality": "uncertain", "loss": "uncertain", "critical": "uncertain"},
              needed=59, goal=0.95)
    r = decide(run([weak]), names=NAMES)
    assert r.disposition == "insufficient_evidence"
    assert "Model A" in r.headline


def test_insufficient_but_leaning_fail_says_keep_the_current_model_for_now() -> None:
    a = dm("a", {"quality": "uncertain", "loss": "uncertain", "critical": "uncertain"},
           needed=59, leans={"quality": "fails", "loss": "fails"})
    b = dm("b", {"quality": "uncertain", "critical": "uncertain"}, needed=59,
           leans={"quality": "fails"})
    r = decide(run([a, b]), names=NAMES)
    assert r.disposition == "insufficient_evidence"
    assert r.headline.startswith("Keep Current for now")
    assert r.leaning == "keep_current"
    assert any("most likely" in x and "fail" in x for x in r.would_change)
    assert not any("would settle it, if Model" in x for x in r.would_change)


def test_insufficient_and_leaning_pass_names_the_finalist() -> None:
    a = dm("a", {"quality": "uncertain", "critical": "uncertain"}, needed=73)
    r = decide(run([a]), names=NAMES)
    assert r.leaning == "a"
    assert r.headline.startswith("Keep Current for now") and "Model A" in r.headline
    assert "still allows" in r.headline
    assert any("fresh, independent examples" in x for x in r.would_change)
    assert any("73" in x and "not a guarantee" in x for x in r.would_change)


def test_would_change_has_no_duplicates() -> None:
    a = dm("a", {"quality": "uncertain", "loss": "uncertain"}, needed=40,
           leans={"quality": "fails"})
    r = decide(run([a]), names=NAMES)
    assert len(r.would_change) == len(set(r.would_change))


def test_exposed_groups_only_suggest_verifying_again() -> None:
    a = dm("a", {"quality": "meets"})
    r = decide(run([a]), names=NAMES,
               holdout_spent=["group reports was seen before this run: x in probe run p"])
    assert r.disposition == "insufficient_evidence"
    assert any("verify again" in x.lower() and "left out" in x for x in r.would_change)
