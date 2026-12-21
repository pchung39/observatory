"""A small project whose cases an agent drafted and nobody has confirmed yet."""

from pathlib import Path

WORKLOADS = """\
version: 1
workloads:
  - id: receipts
    description: Reads vendor, amount and currency from receipt text.
    task_type: extraction
    sources: [src/extract.ts:9]
    request:
      system: Answer with JSON only.
      user: "Receipt:\\n{text}"
    required: {json_output: true}
    critical_errors: [zero_amount]
"""

DEPLOYMENTS = """\
version: 1
deployments:
  - id: current
    role: incumbent
    provider: anthropic
    model: claude-sonnet-4-5
    base_url: https://api.anthropic.com
    api_key_env: ANTHROPIC_API_KEY
"""

CASES = """\
# Drafted by the agent from the receipt samples. Confirm each with `observatory cases confirm`.
version: 1
workload: receipts

x-json: &json {type: json_object}

cases:
  - id: cafe
    group: cafe
    split: dev
    origin: generated
    tags: [total]
    input: {text: "BLUE DOOR CAFE  TOTAL USD 18.40"}
    expect: [*json, {type: field_equals, field: amount, value: 18.4}]
    confirmed: false

  - id: taxi
    group: taxi
    split: dev
    origin: generated
    tags: [missing]
    input: {text: "METRO CAB  Fare [smudged]"}
    expect: [*json, {type: field_equals, field: amount, value: null}]
    confirmed: false   # the total cannot be read

  - id: hotel
    group: hotel
    split: holdout
    origin: generated
    tags: [total]
    input: {text: "Hotel Kawabata  Total 12,800 yen"}
    expect:
      - *json
      - {type: field_equals, field: currency, value: JPY}
    confirmed: false
"""


def make(repo: Path) -> Path:
    """Write the project under repo/.observatory and return the repo."""
    root = repo / ".observatory"
    (root / "cases").mkdir(parents=True)
    (root / "workloads.yaml").write_text(WORKLOADS)
    (root / "deployments.yaml").write_text(DEPLOYMENTS)
    (root / "cases" / "receipts.yaml").write_text(CASES)
    return repo
