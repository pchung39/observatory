# Milestone 1 · Golden example, offline

Status: tasks 0–9 done 2026-12-20 · CI not yet run (branch not pushed) · README refresh pending · SPEC §11, milestone 1

**Done when** a clean checkout runs the whole flow with no credentials, explains a
wrong-environment answer, and an end-to-end test of that run passes in CI.

**Why offline first.** An offline provider replays scripted answers, so storage,
grading, comparison and the report are built and tested for free and
deterministically. Real APIs come in milestone 2.

**The example** (`examples/support-logs/`): one model call answers
`{"deployment_id": ...}` from log records. About 20 cases cover plain matches,
staging lookalikes, missing records (answer null), aliases and an ambiguous
request, split dev/holdout by service. Three scripted deployments: an incumbent
that is mostly right, candidate A that picks staging lookalikes, and candidate B
that breaks JSON and hits a timeout and a rate limit.

**Error categories without guessing.** A case lists known wrong answers and what
they mean (`dep-stg-7f3b: wrong_environment`). The grader looks them up.

| # | Task | Test proves |
| --- | --- | --- |
| 0 | Scaffold `src/observatory/`, CI | pytest and ruff pass on an empty package |
| 1 | Contracts: Workload, Deployment, Case + checks, Trial | Rejects duplicate IDs, missing workload, unknown fields, a group across splits |
| 2 | Support-logs example | Loads; every category present in both splits |
| 3 | Port the adapter interface and client timing | Client events only; missing is None, never 0 |
| 4 | Offline provider | Same events as a real provider; errors as error events |
| 5 | Runner and store | Every attempt stored with raw files, failures included |
| 6 | Checks and error categories (adds `jsonschema`) | Staging ID fails as wrong_environment; timeout is infrastructure_failure |
| 7 | Paired comparison | fixed − broken = change in correct answers |
| 8 | Terminal report, `run` and `report` | Statuses, paired table, categories with examples, next test, dev-set caveat |
| 9 | End-to-end golden test | Output matches a checked-in expected report |

Decisions: `jsonschema` approved; Jinja2 dropped until Studio; GitHub Actions CI.
Later milestones: tool-call checks, budgets, resume, real providers. README refresh at the end.
