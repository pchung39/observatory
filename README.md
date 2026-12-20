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

```text
Observatory · deployment-lookup · run r-20261220-...
dev split · 9 confirmed cases
Offline example: answers and timings are scripted, not measured.

Screen
  deployment   status       passed  errors  p50 first text  p50 total  cost/case  cost/pass
  incumbent    baseline        9/9       0          668 ms     976 ms   $0.00080   $0.00080
  cand-a       advance         6/9       0          158 ms     296 ms   $0.00005   $0.00007
  cand-b       incomplete      5/9       2          229 ms     418 ms   $0.00013   $0.00018

Paired with the incumbent (same cases)
  cand-a vs incumbent: fixed 0 · broken 3 · net -3 · 9 comparable · 0 incomplete
    critical: checkout-lookalike, notifications-lookalike, search-missing
  cand-b vs incumbent: fixed 0 · broken 2 · net -2 · 7 comparable · 2 incomplete

What went wrong
  cand-a
    wrong_environment ×3
      checkout-lookalike: answered 'dep-7f3a27', expected 'dep-7f3a21'
      ...
  cand-b
    bad_format ×2
      payments-alias: right value in the wrong format: 'The live payments deployment is dep-p9x210.'
    infrastructure_failure ×2 (not graded)
      ...

Next tests
  cand-a: distractor: replace the lookalike records with unrelated ones, holding length,
          position and question fixed. If accuracy recovers, the lookalikes cause the errors.
  cand-b: schema_mode: compare prompt-only JSON with native schema enforcement. ...

Evidence limits
  This is the dev split: use it to rank and investigate, not to decide.
  A switch needs a frozen finalist run against the incumbent on the holdout.
```

Run the untouched holdout with `--split holdout`. On those cases cand-b is perfect and the
incumbent misses an ambiguous question, which is why dev results rank and holdout results decide.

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
  runs/                        SQLite store and raw requests/responses (git-ignored)
```

See [`examples/support-logs/`](examples/support-logs/) for a complete set.

## Status and roadmap

This is early. **Milestone 1 is done**: data contracts, the golden example, an offline provider,
deterministic grading with error categories, paired comparison, a terminal report, and an
end-to-end golden test. There are no real-provider calls yet.

| # | Milestone | |
| --- | --- | --- |
| 1 | Golden example, offline | ✅ |
| 2 | Real inference: hosted providers, budget caps, resume | next |
| 3 | Model selection: a sourced open-weight catalog and `candidates` | |
| 4 | Investigations: position, distractor and retrieval tests | |
| 5 | Recommendation: holdout runs, confidence intervals, four dispositions | |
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
