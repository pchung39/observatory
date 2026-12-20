"""The golden example must be valid, balanced, and its answer key must match its logs."""

import re
from pathlib import Path

import pytest

from observatory.contracts import FieldEquals, load_project

EXAMPLE = Path(__file__).parent.parent / "examples" / "support-logs"
CATEGORIES = {"match", "lookalike", "missing", "alias", "ambiguous"}
LINE = re.compile(r"service=(\S+) env=(\S+) deploy=(\S+)")
ENV_ALIASES = {"production": "production", "prod": "production", "prd": "production",
               "staging": "staging", "stg": "staging"}


@pytest.fixture(scope="module")
def project():
    return load_project(EXAMPLE / ".observatory")


@pytest.fixture(scope="module")
def cases(project):
    return project.cases["deployment-lookup"].cases


def records(path: Path) -> set[tuple[str, str, str]]:
    """(service, environment, deployment id) for every deploy line in a log."""
    out = set()
    for line in path.read_text().splitlines():
        m = LINE.search(line)
        if m:
            out.add((m.group(1), ENV_ALIASES[m.group(2)], m.group(3)))
    return out


def one_char_apart(a: str, b: str) -> bool:
    return len(a) == len(b) and sum(x != y for x, y in zip(a, b, strict=True)) == 1


def expected_id(case) -> str | None:
    return next(c.value for c in case.expect if isinstance(c, FieldEquals))


def test_project_loads_with_three_deployments(project) -> None:
    assert project.incumbent.id == "incumbent"
    assert {d.id for d in project.deployments} == {"incumbent", "cand-a", "cand-b"}
    assert all(d.provider == "offline" for d in project.deployments)


def test_every_case_has_one_category(cases) -> None:
    for c in cases:
        assert len(set(c.tags) & CATEGORIES) == 1, c.id


@pytest.mark.parametrize("split", ["dev", "holdout"])
def test_every_category_is_in_both_splits(cases, split) -> None:
    present = {t for c in cases if c.split == split for t in c.tags} & CATEGORIES
    assert present == CATEGORIES


def test_cases_are_confirmed_fixtures(cases) -> None:
    assert len(cases) >= 15
    assert all(c.confirmed and c.origin == "fixture" for c in cases)


def test_input_files_exist(cases) -> None:
    for c in cases:
        for path in c.files.values():
            assert (EXAMPLE / path).is_file(), f"{c.id}: {path}"


def test_answer_key_matches_the_logs(cases) -> None:
    """An expected ID must be a real record; null is right only when no single record fits."""
    for c in cases:
        recs = records(EXAMPLE / c.files["logs"])
        want = expected_id(c)
        env = "staging" if "staging" in c.tags else "production"
        if want is None:
            if "missing" in c.tags:
                service = c.input["service"]
                assert not any(s == service and e == env for s, e, _ in recs), c.id
            else:  # ambiguous: more than one service has a record in that environment
                assert len({s for s, e, _ in recs if e == env}) > 1, c.id
        else:
            matches = {d for s, e, d in recs if s == c.input["service"] and e == env}
            assert matches == {want}, c.id


def test_known_wrong_answers_are_really_wrong(cases) -> None:
    for c in cases:
        recs = records(EXAMPLE / c.files["logs"])
        ids = {d for _, _, d in recs}
        for kw in c.known_wrong:
            assert kw.value != expected_id(c), c.id
            if kw.value is not None:
                assert kw.value in ids, f"{c.id}: {kw.value} is not in the logs"


def test_lookalikes_differ_by_one_character(cases) -> None:
    for c in (c for c in cases if "lookalike" in c.tags):
        want = expected_id(c)
        wrong = [kw.value for kw in c.known_wrong if kw.category == "wrong_environment"]
        assert wrong, c.id
        assert any(one_char_apart(w, want) for w in wrong), c.id


def test_every_offline_deployment_scripts_every_case(project, cases) -> None:
    from observatory.runner.offline import load_script

    for d in project.deployments:
        script = load_script(EXAMPLE / ".observatory" / d.script)
        assert set(script.responses) == {c.id for c in cases}, d.id
