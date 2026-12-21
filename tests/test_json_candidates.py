"""`candidates --json`: the picks with their reasons and evidence, agreeing with the text."""

import json
from pathlib import Path

from test_candidates_cli import candidates, repo  # noqa: F401  (fixture)

from observatory.selection.view import ROLE


def test_json_agrees_with_the_plain_view(repo: Path) -> None:  # noqa: F811
    before = (repo / ".observatory" / "deployments.yaml").read_text()
    r = candidates(repo, "--json")
    assert r.exit_code == 0, r.output
    data = json.loads(r.output)
    text = candidates(repo, "--view", "plain").output
    assert (data["version"], data["kind"], data["workload"]) == (
        "1", "candidates", "deployment-lookup")
    prof = data["profile"]
    assert prof["confirmed_cases"] == 17 and prof["needs_json"] is True
    assert f"context ≥ {prof['context_needed']:,} tokens" in text
    assert f"{data['eligible']} eligible endpoints, {data['excluded']} excluded." in text
    assert sum(data["excluded_by_rule"].values()) == data["excluded"]
    assert [p["role"] for p in data["picks"]] == ["strongest", "best_value", "cheapest"]
    for p in data["picks"]:
        assert f"{ROLE[p['role']]}: {p['name']} ({p['model_id']})" in text
        assert p["hypothesis"] in text and all(x in text for x in p["reasons"])
        assert all(f"[{x['tier']}] {x['label']}" in text for x in p["evidence"])
        assert p["host"] and p["deployment_id"]
    assert data["next"] == ["observatory candidates --workload deployment-lookup --add"]
    assert (repo / ".observatory" / "deployments.yaml").read_text() == before


def test_json_does_not_add(repo: Path) -> None:  # noqa: F811
    r = candidates(repo, "--json", "--add")
    assert r.exit_code == 2 and "--add" in r.output
