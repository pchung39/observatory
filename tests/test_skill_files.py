"""The shipped skill: well formed, calls real commands, and holds no fixture answers."""

import re
from pathlib import Path

import yaml
from typer.testing import CliRunner

from observatory.cli import app

SKILL = Path(__file__).parent.parent / "skills" / "observatory"
FIXTURE_ANSWERS = ("LOOKUP_MODEL", "frontier-model", "deployment_id", "lookup.py",
                   "support-logs", "dep-", "staging ID", "RECEIPT_MODEL", "extractReceipt",
                   "fileExpense", "Blue Door", "receipts", "claude-sonnet-4-5")


def text() -> str:
    return "\n".join(p.read_text() for p in sorted(SKILL.rglob("*.md")))


def test_skill_has_frontmatter_with_name_and_description() -> None:
    head = (SKILL / "SKILL.md").read_text().split("---")[1]
    meta = yaml.safe_load(head)
    assert meta["name"] == "observatory" and len(meta["description"]) > 40


def test_every_command_the_skill_names_exists() -> None:
    commands = set(re.findall(r"observatory ([a-z]+)", text()))
    assert "discover" in commands
    for cmd in commands:
        r = CliRunner().invoke(app, [cmd, "--help"])
        assert r.exit_code == 0, f"the skill names `observatory {cmd}`, which does not exist"


def test_the_skill_holds_no_fixture_answers() -> None:
    body = text()
    leaked = [a for a in FIXTURE_ANSWERS if a in body]
    assert not leaked, f"fixture-specific answers in the shipped skill: {leaked}"


def test_references_named_in_the_skill_exist() -> None:
    for ref in re.findall(r"references/[a-z-]+\.md", text()):
        assert (SKILL / ref).exists(), ref


def test_yaml_templates_in_the_skill_match_the_contracts() -> None:
    from observatory.contracts.case import CaseFile
    from observatory.contracts.deployment import DeploymentsFile
    from observatory.contracts.workload import WorkloadsFile

    blocks = re.findall(r"```yaml\n(.*?)```", text(), re.S)
    models = {"workloads": WorkloadsFile, "deployments": DeploymentsFile, "cases": CaseFile}
    seen = set()
    for block in blocks:
        data = yaml.safe_load(block)
        key = next(k for k in models if k in data)
        models[key].model_validate(data)
        seen.add(key)
    assert seen == set(models)


def test_every_option_the_skill_uses_exists() -> None:
    from typer.main import get_command

    root = get_command(app)
    for cmd, args in re.findall(r"`observatory ([a-z]+)((?: [^`]*)?)`", text()):
        target = root.commands[cmd]
        rest = args.split()
        if hasattr(target, "commands") and rest:
            target = target.commands[rest[0]]
        known = {o for p in target.params for o in p.opts}
        for flag in re.findall(r"--[a-z-]+", args):
            assert flag in known, f"`observatory {cmd}` has no {flag}"
