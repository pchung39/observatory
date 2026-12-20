"""A synthetic offline project large enough for every disposition.

140 confirmed cases: 20 dev (2 groups) and 120 holdout (12 groups of 10). Scripted models:
- incumbent: misses 2 holdout cases (answers null)
- good: passes everything, cheaper            -> pilot open weights
- split: right except all of group h11, where it returns the staging ID (critical)
  -> fails alone; the rule "split-for-most" routes h11 to the current model -> pilot hybrid
- crit: 3 staging IDs (critical) on easy groups -> keep the current model
"""

from pathlib import Path

import yaml

DEV = [f"d{g}" for g in range(2)]
HOLD = [f"h{g}" for g in range(12)]


def _cases() -> list[dict]:
    out = []
    for groups, split in ((DEV, "dev"), (HOLD, "holdout")):
        for g in groups:
            for i in range(10):
                cid = f"{g}-{i}"
                out.append({
                    "id": cid, "group": g, "split": split, "origin": "generated",
                    "critical": i == 0, "input": {"service": g, "question": f"id for {cid}?"},
                    "expect": [{"type": "json_object"},
                               {"type": "field_equals", "field": "deployment_id",
                                "value": f"prod-{cid}"}],
                    "known_wrong": [{"field": "deployment_id", "value": f"stg-{cid}",
                                     "category": "wrong_environment"},
                                    {"field": "deployment_id", "value": None,
                                     "category": "missing_id"}],
                    "confirmed": True})
    return out


def _answer(model: str, case: dict) -> str | None:
    cid, g = case["id"], case["group"]
    if model == "incumbent" and cid in ("h0-3", "h1-3"):
        return None
    if model == "split" and g == "h11":
        return f"stg-{cid}"
    if model == "crit" and cid in ("h2-5", "h3-5", "h4-5"):
        return f"stg-{cid}"
    return f"prod-{cid}"


def _script(model: str, cases: list[dict], total_ms: int) -> dict:
    responses = {}
    for c in cases:
        value = _answer(model, c)
        text = '{"deployment_id": null}' if value is None else f'{{"deployment_id": "{value}"}}'
        responses[c["id"]] = {"text": text, "input_tokens": 200, "output_tokens": 10,
                              "first_byte_ms": total_ms // 4, "first_content_ms": total_ms // 2,
                              "total_ms": total_ms}
    return {"version": 1, "responses": responses}


def make_project(repo: Path) -> Path:
    root = repo / ".observatory"
    (root / "cases").mkdir(parents=True)
    (root / "offline").mkdir()
    workload = {
        "id": "lookup", "description": "Synthetic deployment lookup.",
        "task_type": "extraction",
        "request": {"system": "Answer with JSON.", "user": "{question}"},
        "required": {"json_output": True}, "traffic": {"calls_per_day": 1000},
        "critical_errors": ["wrong_environment"],
        "acceptance": {"min_quality": 0.95, "max_loss": 0.02, "max_critical_rate": 0.05,
                       "max_p95_ms": 3000, "goal": "cost", "min_improvement": 0.2},
        "hybrid": [{"name": "split-for-most", "send_to": "split",
                    "when": {"service": HOLD[:11] + DEV}}]}
    (root / "workloads.yaml").write_text(yaml.safe_dump({"version": 1,
                                                         "workloads": [workload]}))
    price = {"source": "illustrative", "as_of": "2026-12-20"}
    deps = [{"id": "incumbent", "name": "Current Model", "role": "incumbent",
             "provider": "offline", "model": "current", "script": "offline/incumbent.yaml",
             "price": {"input_per_mtok": 3.0, "output_per_mtok": 15.0, **price}}]
    for d, name in (("good", "Good Model"), ("split", "Split Model"), ("crit", "Risky Model")):
        deps.append({"id": d, "name": name, "role": "candidate", "provider": "offline",
                     "model": d, "script": f"offline/{d}.yaml",
                     "price": {"input_per_mtok": 0.2, "output_per_mtok": 0.6, **price}})
    (root / "deployments.yaml").write_text(yaml.safe_dump({"version": 1, "deployments": deps}))
    cases = _cases()
    (root / "cases" / "lookup.yaml").write_text(yaml.safe_dump(
        {"version": 1, "workload": "lookup", "cases": cases}))
    for model, ms in (("incumbent", 900), ("good", 400), ("split", 350), ("crit", 300)):
        (root / "offline" / f"{model}.yaml").write_text(yaml.safe_dump(
            _script(model, cases, ms)))
    return repo
