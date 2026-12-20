# Milestone 2 · Real inference

Status: approved 2026-12-20 · SPEC §11, milestone 2

**Done when** the incumbent and one hosted open-weight candidate run on approved
examples, and an interrupted run resumes without repeating calls.

| # | Task | Test proves |
| --- | --- | --- |
| 1 | Port OpenAI-compatible and Anthropic adapters; record the served model; missing key fails loudly | Mocked HTTP: event order, errors as trials, no key in raw logs |
| 2 | Cost ceiling per call: input bytes × input price + output cap × output price; plus a typical estimate (chars ÷ 4) | The ceiling is never below the real cost; unpriced deployments are refused |
| 3 | `observatory plan`: freeze workload, case ids + input hashes, deployments, split, repeats, output cap, budget into `.observatory/plans/<id>.yaml`; print requests, typical and ceiling cost, destinations with case counts, one sample payload | Round-trips; `run --plan` refuses if a case changed |
| 4 | Approval: `run --plan` asks before sending; `--yes` for the skill | Nothing is sent without approval |
| 5 | Budget ledger: reserve the ceiling before each call, settle to actual after; pause when the budget can't cover the next call | Never exceeds the budget, retries included |
| 6 | Checkpoints, `resume`, cancellation: sent before the call, done after; crashed in-flight trials are uncertain and resent only with `--retry-uncertain` | Simulated crash and interrupt repeat nothing |
| 7 | Retries with backoff (each attempt a row) and `--repeats N` (Retest status) | Retries visible; a flaky case gets Retest |
| 8 | Live run on support-logs: incumbent + one open-weight model via OpenRouter, small budget | The milestone's done-when |

Decisions: OpenRouter for the candidate; terminal approval plus `--yes`; bytes-based
ceiling for reservations with a typical estimate alongside. Sequential runs; concurrency
and the EvalScope experiment are deferred.
