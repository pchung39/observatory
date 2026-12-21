# Plan: M4 investigations

An investigation tests one falsifiable hypothesis about a candidate's failures by changing one
thing in the request, replaying the same dev cases, and reporting per case what was fixed,
broken or unchanged (SPEC §8). Graders are unchanged. One PR.

## Tests

| Test | Change | Calls | Shows |
| --- | --- | --- | --- |
| `input_integrity` | none: reads the screen run's raw requests | free | whether the expected record reached the model; truncation from server token counts |
| `position` | the target record moved to 0, 25, 50, 75, 100% depth | 5 per case | whether placement changes recall |
| `distractor` | records holding a known wrong value replaced by neutral records from the same file | 1 per case | whether lookalikes cause the errors |
| `retrieval --field F` | only records containing the request field's value kept | 1 per case | whether a metadata filter fixes it end to end; a dropped target counts as a failure |
| `schema_mode` | native schema enforcement, prompt unchanged | 1 per case | whether format failures are the output contract |

Records are lines of a file input (logs, CSV, JSONL). A case a test cannot change is listed as
not applicable, with the reason, and not sent.

## Decisions (approved)

1. The answer key locates records to build a stimulus (the line holding the expected value, or
   a known wrong value). It never ranks or chooses; the report says it was used this way.
2. Each investigation runs the unchanged baseline and the change in the same run, paired by
   case, so drift and run-to-run variation are held fixed.
3. One PR, including verification of an actionable change (`retrieval`, `schema_mode`) on the
   holdout: `observatory verify --run S --finalist D --variant V`. `position` and
   `distractor` are diagnostic and cannot be verified.

## Tasks (one commit each, tests first)

1. Interventions as pure functions on a case's inputs, each returning the changed inputs and
   what changed, or why it does not apply.
2. Runner support: plan kind `investigate`, trials keyed by intervention, raw files per
   intervention, offline scripts with variant answers, resume.
3. `observatory investigate --run --test --deployment [--field] [--budget-usd] [--dry-run]
   [--json] [--yes]`, and `input_integrity` without calls.
4. The investigation report: paired changes per intervention, cost, what changed, a fixed
   interpretation rule and next step; plain, pretty, JSON and `report RUN`; a golden offline
   story (distractor fixes the lookalikes, retrieval by service does not, schema mode fixes
   format).
5. Verify a variant: the finalist runs with its frozen change on the holdout against the
   current model; the recommendation names the change.

Dev cases only. No new dependencies. The skill's investigate step is M6.6.
