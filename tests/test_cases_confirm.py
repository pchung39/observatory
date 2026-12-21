"""observatory cases confirm: the developer, not the agent, approves each expected answer."""

import json
import shutil
from pathlib import Path

import pytest
from projects import drafts
from typer.testing import CliRunner

from observatory.cases import confirm as confirm_mod
from observatory.cases.confirm import ConfirmError, set_confirmed, status
from observatory.cases.review import review
from observatory.cli import app
from observatory.contracts import load_project
from observatory.plan import PlanError, build_plan

SUPPORT = Path(__file__).parent.parent / "examples" / "support-logs"
cli = CliRunner()


@pytest.fixture
def draft(tmp_path: Path) -> Path:
    return drafts.make(tmp_path / "app")


def cases_file(repo: Path) -> Path:
    return repo / ".observatory" / "cases" / "receipts.yaml"


def confirm(repo: Path, *args: str, answers: str = "") -> object:
    return cli.invoke(app, ["cases", "confirm", "receipts", *args, "--project", str(repo)],
                      input=answers)


@pytest.fixture
def terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(confirm_mod, "interactive", lambda: True)


def test_without_a_terminal_it_refuses_and_changes_nothing(draft: Path) -> None:
    before = cases_file(draft).read_text()
    r = confirm(draft, "cafe", answers="y\n")
    assert r.exit_code == 2  # type: ignore[attr-defined]
    assert "interactive terminal" in r.output  # type: ignore[attr-defined]
    assert "an agent cannot confirm" in r.output  # type: ignore[attr-defined]
    assert cases_file(draft).read_text() == before
    assert not (draft / ".observatory" / "confirmations.jsonl").exists()


def test_the_developer_answers_each_case(draft: Path, terminal: None) -> None:
    before = cases_file(draft).read_text()
    r = confirm(draft, answers="y\nn\ny\n")
    assert r.exit_code == 0, r.output  # type: ignore[attr-defined]
    out = r.output  # type: ignore[attr-defined]
    assert "METRO CAB" in out and "amount is null" in out
    assert "2 confirmed, 1 left as a draft" in out
    p = load_project(draft / ".observatory")
    got = {c.id: c.confirmed for c in p.cases["receipts"].cases}
    assert got == {"cafe": True, "taxi": False, "hotel": True}
    after = cases_file(draft).read_text()
    changed = [(a, b) for a, b in zip(before.splitlines(), after.splitlines(), strict=True)
               if a != b]
    assert changed == [("    confirmed: false", "    confirmed: true")] * 2
    assert "# Drafted by the agent" in after and "&json" in after
    assert "# the total cannot be read" in after


def test_each_confirmation_is_recorded_with_a_fingerprint(draft: Path, terminal: None) -> None:
    confirm(draft, "cafe", answers="y\n")
    lines = (draft / ".observatory" / "confirmations.jsonl").read_text().splitlines()
    [rec] = [json.loads(x) for x in lines]
    assert (rec["workload"], rec["case"]) == ("receipts", "cafe")
    assert len(rec["fingerprint"]) == 64 and rec["at"]
    assert status(load_project(draft / ".observatory"), "receipts")["cafe"] == "confirmed"


def test_a_case_changed_after_confirmation_is_caught(draft: Path, terminal: None) -> None:
    confirm(draft, "cafe", answers="y\n")
    path = cases_file(draft)
    path.write_text(path.read_text().replace("value: 18.4", "value: 0"))
    p = load_project(draft / ".observatory")
    assert status(p, "receipts")["cafe"] == "changed"
    assert any("changed after it was confirmed: cafe" in w for w in review(p, "receipts").warnings)
    with pytest.raises(PlanError, match="cafe changed after it was confirmed"):
        build_plan(p, "receipts", split="dev")
    r = confirm(draft, "cafe", answers="y\n")
    assert r.exit_code == 0, r.output  # type: ignore[attr-defined]
    assert status(load_project(draft / ".observatory"), "receipts")["cafe"] == "confirmed"


def test_a_file_input_that_changes_also_counts(tmp_path: Path, terminal: None) -> None:
    repo = drafts.make(tmp_path / "app")
    (repo / "samples").mkdir()
    (repo / "samples" / "cafe.txt").write_text("TOTAL USD 18.40\n")
    path = cases_file(repo)
    path.write_text(path.read_text().replace(
        'input: {text: "BLUE DOOR CAFE  TOTAL USD 18.40"}', "files: {text: samples/cafe.txt}\n"
        "    input: {}"))
    confirm(repo, "cafe", answers="y\n")
    (repo / "samples" / "cafe.txt").write_text("TOTAL USD 81.40\n")
    assert status(load_project(repo / ".observatory"), "receipts")["cafe"] == "changed"


def test_confirmed_by_hand_is_flagged(tmp_path: Path) -> None:
    repo = tmp_path / "support"
    shutil.copytree(SUPPORT / ".observatory", repo / ".observatory",
                    ignore=shutil.ignore_patterns("runs"))
    p = load_project(repo / ".observatory")
    assert set(status(p, "deployment-lookup").values()) == {"by hand"}
    assert any("17 confirmed cases have no confirmation record" in w
               for w in review(p, "deployment-lookup").warnings)


def test_a_case_not_in_block_style_is_refused(draft: Path) -> None:
    path = cases_file(draft)
    path.write_text(path.read_text() + "  - {id: flow, group: flow, split: dev, origin: "
                    "generated, input: {text: x}, expect: [*json], confirmed: false}\n")
    before = path.read_text()
    with pytest.raises(ConfirmError, match="flow"):
        set_confirmed(path, "flow")
    assert path.read_text() == before


def test_unknown_and_already_confirmed_ids(draft: Path, terminal: None) -> None:
    r = confirm(draft, "nope", answers="")
    assert r.exit_code == 2 and "no case 'nope'" in r.output  # type: ignore[attr-defined]
    confirm(draft, "cafe", answers="y\n")
    r = confirm(draft, "cafe", answers="")
    assert r.exit_code == 0 and "already confirmed" in r.output  # type: ignore[attr-defined]
