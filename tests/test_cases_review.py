"""observatory cases review: what the evidence covers, and what is still a draft (M6.3)."""

import json
import shutil
from pathlib import Path

import pytest
from projects import drafts
from typer.testing import CliRunner

from observatory.cases.review import review
from observatory.cli import app
from observatory.contracts import load_project

SUPPORT = Path(__file__).parent.parent / "examples" / "support-logs"
cli = CliRunner()


@pytest.fixture
def support(tmp_path: Path) -> Path:
    repo = tmp_path / "support"
    for part in ("app", "logs", ".observatory"):
        shutil.copytree(SUPPORT / part, repo / part, ignore=shutil.ignore_patterns("runs"))
    return repo


@pytest.fixture
def draft(tmp_path: Path) -> Path:
    return drafts.make(tmp_path / "app")


def test_confirmed_example_coverage(support: Path) -> None:
    r = review(load_project(support / ".observatory"), "deployment-lookup")
    assert (r.cases.total, r.cases.confirmed) == (17, 17)
    assert (r.by_split["dev"].total, r.by_split["holdout"].total) == (9, 8)
    assert r.by_origin == {"fixture": r.cases}
    assert r.by_tag["match"].total == 6 and r.critical.total == 5
    assert len([g for g in r.groups if g.split == "holdout"]) == 5
    assert r.unconfirmed == []
    assert not any("generated" in w for w in r.warnings)


def test_drafts_are_listed_with_their_checks_in_words(draft: Path) -> None:
    r = review(load_project(draft / ".observatory"), "receipts")
    assert (r.cases.total, r.cases.confirmed) == (3, 0)
    assert [d.id for d in r.unconfirmed] == ["cafe", "taxi", "hotel"]
    taxi = r.unconfirmed[1]
    assert (taxi.split, taxi.group, taxi.origin) == ("dev", "taxi", "generated")
    assert taxi.checks == ["valid JSON", "amount is null"]
    assert r.unconfirmed[0].checks == ["valid JSON", "amount = 18.4"]
    assert r.unconfirmed[2].checks == ["valid JSON", 'currency = "JPY"']
    assert taxi.input == {"text": "METRO CAB  Fare [smudged]"}


def test_warnings_name_what_the_evidence_cannot_show(draft: Path) -> None:
    warnings = " | ".join(review(load_project(draft / ".observatory"), "receipts").warnings)
    assert "every case is generated" in warnings
    assert "1 holdout group" in warnings
    assert "zero_amount" in warnings and "no case" in warnings
    assert "tag missing has no holdout cases" in warnings
    assert "3 cases are not confirmed" in warnings


def test_review_cli_json_and_plain(draft: Path) -> None:
    r = cli.invoke(app, ["cases", "review", "receipts", "--project", str(draft), "--json"])
    assert r.exit_code == 0, r.output
    data = json.loads(r.output)
    assert data["version"] == "1" and len(data["unconfirmed"]) == 3
    r = cli.invoke(app, ["cases", "review", "receipts", "--project", str(draft),
                         "--view", "plain"])
    assert r.exit_code == 0, r.output
    assert "0 of 3 confirmed" in r.output and "taxi" in r.output and "amount is null" in r.output
    assert "observatory cases confirm receipts" in r.output


def test_review_writes_nothing(draft: Path) -> None:
    before = sorted((str(p), p.stat().st_mtime_ns) for p in draft.rglob("*"))
    for args in (["--json"], ["--view", "plain"], ["--view", "pretty"]):
        assert cli.invoke(app, ["cases", "review", "receipts", "--project", str(draft),
                                *args]).exit_code == 0
    assert sorted((str(p), p.stat().st_mtime_ns) for p in draft.rglob("*")) == before


def test_an_unknown_workload_is_an_error(draft: Path) -> None:
    r = cli.invoke(app, ["cases", "review", "nope", "--project", str(draft)])
    assert r.exit_code == 2 and "receipts" in r.output
