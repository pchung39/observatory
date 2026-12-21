<p align="center">
  <img src="docs/assets/observatory-mark.svg" width="112" height="112" alt="Observatory mark: an amber circle and a teal circle overlap in a white lens with a dark point at its center">
</p>

<h1 align="center">Observatory</h1>

<p align="center">
  <b>An open-weight inference engineer that lives inside your coding agent.</b><br>
  Should this workload move to an open-weight model? Observatory tests it on your app's own cases,<br>
  shows where candidates fail and why, and only recommends a switch the evidence supports.
</p>

<p align="center">
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-3776ab">
  <img alt="Status: milestone 1 of 7" src="https://img.shields.io/badge/status-milestone%201%20of%207-f4a259">
  <img alt="Runs locally" src="https://img.shields.io/badge/runs-locally-1fa3b8">
</p>

---

You call a frontier model somewhere in your app: classifying tickets, extracting fields,
answering from logs. Open-weight models are much cheaper, and some are good enough for
some of that work. Which work, which model, and what breaks if you switch? Generic
benchmarks can't answer that. Your own cases can.

Observatory is built for one developer question:

> Which open-weight model should handle this workload? Show me where it fails, what I can
> change, and whether switching is worth it.

It is **opinionated and honest**. It will tell you a small open model suits this workload;
that your retrieval step, not the model, causes the misses; to keep the current model here;
or that there isn't enough evidence yet. Keeping what you have is a perfectly good answer.

## The trust rule

**The agent proposes. You confirm what "correct" means. A deterministic engine decides.**

Your coding agent reads your repo and drafts cases, candidates and experiments. You confirm the
expected answers. Then a versioned engine with fixed rules runs, grades and compares. The agent
never grades its own guesses, and every claim in a report links back to the cases, settings and
raw responses behind it.

## How an investigation goes

| Step | What you see |
| --- | --- |
| **Discover** | "I found three model calls. This one already has useful tests." |
| **Define success** | "Which mistakes matter? What's your traffic?" |
| **Review** ⏸ | Cases, providers, estimated cost, and exactly what data leaves your machine |
| **Screen** | "Two candidates passed. One broke the output format." |
| **Investigate** ⏸ | "It picks staging instead of production. Let's test why." |
| **Replay** | "Reordering fixed some cases and broke others." |
| **Decide** | "Pilot this model for these requests; keep the current one elsewhere." |
| **Reuse** | A saved case suite you can rerun when a prompt or provider changes |

⏸ = Observatory stops and waits for you. Nothing paid or external runs without your approval.

## Try it (offline, no keys)

The engine core works today on a built-in example: a support tool that finds a production
deployment ID in log records, where staging IDs differ from production by one character.
Three scripted deployments stand in for real models, so this costs nothing and gives the
same result every time.

```sh
git clone https://github.com/pchung39/observatory.git && cd observatory
uv sync
uv run observatory run --project examples/support-logs --workload deployment-lookup
```

In a terminal, the report looks like this:

<p align="center">
  <img src="docs/assets/report-example.svg" alt="Observatory report: a bottom-line card per candidate, a scoreboard, a case-by-case grid, and the comparison with the current model" width="100%">
</p>

How to read it:

- **Bottom line:** one card per candidate. It has a status, a one-sentence takeaway, quality,
  critical failures, speed and cost against the current model, and the next test to run.
  The takeaway comes from fixed rules over the grades, never from a model's opinion.
- **Scoreboard:** one row per model, with one coloured block per case.
- **Case by case:** ✓ pass, ◐ right value in the wrong format, ✗ wrong answer, ! no answer,
  ★ critical case. A column of ◐ means a format problem, not a knowledge problem.
- **Against the current model:** cases fixed and broken on the same inputs, and how many of
  the broken ones are only format problems.

When the output goes to a file, a pipe or a coding agent, Observatory prints the same content
as plain text instead. Choose either with `--view pretty` or `--view plain`; `NO_COLOR` also
selects plain.

Run the untouched holdout with `--split holdout`. On those cases Open Model B is perfect and
the current model misses an ambiguous question, which is why dev results rank and holdout
results decide.

## Choosing candidates

Observatory picks open-weight candidates for one workload from a catalog of real hosts:

```sh
uv run observatory catalog sync --project .     # public data from OpenRouter and Hugging Face
uv run observatory candidates --workload deployment-lookup --project .
```

- **A candidate is an endpoint:** model × host × precision × service tier. The same model can
  be fp8 on one host and bf16 on another, at different prices.
- **Eligibility first.** Each endpoint is checked against what the workload needs (schema-
  enforced JSON, tools, context, output cap) and your constraints in `workloads.yaml`
  (license, precision, tier, region, hosts, price). Every exclusion gives one reason.
- **Three picks, three hypotheses, three model families:** the strongest (if it fails too,
  keep the current model), the best value, and the cheapest above a size floor.
- **Your own results come first.** A model that knew the answers but broke the format is
  retested with schema-enforced JSON. A model that made a critical error raises the floor.
- **Evidence is labelled by tier:** own results, independent scores (Artificial Analysis),
  model-card claims, then size as a labelled proxy. Every catalog fact keeps its source.

`--add` writes the picks to `deployments.yaml`, pinned to one host and precision with no
fallbacks. `observatory probe` then checks each pin on the shortest and longest cases: the
pinned host served it, the JSON matches your schema, and no hidden reasoning ran. A failed
probe rules the deployment out in reports, with the reason.

## Investigating failures

A screen says *that* a candidate fails. An investigation tests *why*: it changes one thing,
replays the same dev cases unchanged and changed in one run, and reports each case as fixed,
broken or unchanged.

```sh
uv run observatory investigate --run <screen-run> --test distractor --deployment cand-a \
  --project examples/support-logs
```

| Test | What it changes | Shows |
| --- | --- | --- |
| `input_integrity` | nothing: reads what was sent (free) | whether the right record reached the model, uncut |
| `position` | moves the target record through five depths | whether placement changes recall |
| `distractor` | swaps lookalike records for unrelated ones | whether lookalikes cause the errors |
| `retrieval --field F` | keeps only records matching a request field | whether a filter the app could apply fixes it |
| `schema_mode` | native JSON-schema enforcement, prompt unchanged | whether failures are the output format |

In the example, removing the staging lookalikes fixes all three of Open Model A's wrong
answers, while filtering by service and moving the record change nothing. Schema mode fixes
Open Model B's two format failures. The reading and the next step come from fixed rules, and
the confirmed answer key is only used to find which records to move or replace.

A change an app can make (`retrieval`, `schema_mode`) can then be verified on the holdout:
`observatory verify --run <screen-run> --finalist cand-b --variant schema_mode`.

## Deciding

When screening has a finalist, verify it against the current model on the untouched holdout:

```sh
uv run observatory verify --run <screen-run> --finalist <deployment> --project .
```

- **The bar comes first.** `acceptance` in `workloads.yaml` sets minimum quality, the most
  you will lose against the current model, a bound on critical failures, a latency limit
  and what a switch must improve. Verify refuses to run without it.
- **Every requirement meets, fails or is uncertain.** Quality has a Wilson interval, the
  difference from the current model a paired interval that resamples related cases
  together, and zero critical failures still get an upper bound (8 clean cases: up to 31%).
- **Four answers:** pilot open weights, pilot a hybrid routing rule, keep the current model,
  or insufficient evidence, with how many cases would settle it.
- **The holdout is spent once.** If a finalist, the prompt or the bar changed after an earlier
  holdout run, the report asks for a fresh holdout instead of recommending a pilot.

## What makes a result trustworthy

- **Your cases, confirmed by you.** Cases come from your fixtures and real examples. A case the
  agent drafted doesn't count until you confirm its answer.
- **Known wrong answers are named in advance.** A case can say "`dep-7f3a27` is the staging ID",
  so a miss is reported as `wrong_environment` by lookup, not by a model's opinion.
- **Failures are not quality results.** A timeout is `infrastructure_failure (not graded)`, and
  a paired comparison excludes it rather than counting it as a wrong answer.
- **Paired, not averaged.** Each candidate is compared with the current model on the same cases:
  fixed, broken, both pass, both fail. There is no blended score.
- **Dev ranks, holdout decides.** Related cases are grouped so one never leaks across the split.
- **Everything is kept.** Every attempt's raw request and response is saved, failed ones included.
  Client timings come from `perf_counter_ns`; server timings are stored separately; a missing
  value is missing, never zero.

## Your project's files

Everything lives in `.observatory/` in your repository:

```text
.observatory/
  workloads.yaml               the model calls being assessed and their request templates
  deployments.yaml             the current model and candidates; keys by env-var name only
  cases/<workload>.yaml        confirmed cases, checks, known wrong answers, dev/holdout split
  catalog/snapshot.json        the synced open-weight catalog, with a source for every fact
  catalog/overrides.yaml       facts you verified by hand (optional)
  catalog/measured.yaml        facts the probes measured
  runs/                        SQLite store and raw requests/responses (git-ignored)
```

See [`examples/support-logs/`](examples/support-logs/) for a complete set.

## Status and roadmap

This is early. **Milestones 1–3 are done**: the golden example, deterministic grading,
paired comparison, the report; real inference through OpenAI- and Anthropic-compatible
APIs with plans, approval, budget caps, retries and resume; and model selection with a
sourced catalog, `candidates`, pinning and probes.

| # | Milestone | |
| --- | --- | --- |
| 1 | Golden example, offline | ✅ |
| 2 | Real inference: hosted providers, budget caps, resume | ✅ |
| 3 | Model selection: a sourced open-weight catalog and `candidates` | ✅ |
| 4 | Investigations: position, distractor and retrieval tests | before pilots |
| 5 | Recommendation: holdout runs, confidence intervals, four dispositions | done |
| 6 | The skill: from "investigate my app" to a decision in your coding agent | |
| 7 | Pilots and private alpha | |

The full design is in [SPEC.md](SPEC.md).

## Development

```sh
uv sync
uv run pytest -q
uv run ruff check .
```

To accept an intended change to the golden reports:
`OBSERVATORY_UPDATE_GOLDEN=1 uv run pytest tests/test_golden.py`, then review the diff.
