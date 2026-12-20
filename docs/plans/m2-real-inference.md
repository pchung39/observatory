# Milestone 2 · Real inference

Status: done 2026-12-20 (live run below; live resume tested only with simulated crashes)
Approved 2026-12-20 · SPEC §11, milestone 2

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

## Live run, 2026-12-20

Sonnet 5.5 (incumbent) and Mistral Small 3.2 (candidate) through OpenRouter on the 9 dev
cases, output cap 128 tokens, budget $0.25.

- Cost: typical estimate $0.0092, ceiling $0.0282, actual $0.0087. Every call stayed under
  its reservation (23–56% of the ceiling).
- Sonnet passed 8/9; it explained the ambiguous case in prose before the JSON.
- Mistral passed 0/9, but 8 answers had the right value inside a markdown code fence.
  The one real mistake answered the ambiguous case. Next test: schema mode.
- OpenRouter routed Mistral to two upstream providers (DeepInfra, Parasail).
- The run exposed report fixes: a right `null` answer inside bad formatting went
  unnoticed, "advance" read as a recommendation (renamed "investigate"), "unpriced"
  showed for a priced model with no passes, and long deployment ids broke the columns.
