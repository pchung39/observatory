# Harness profile

Goal: for the workload the developer chose, know what the app depends on in the model's
answer, what happens when the answer is wrong or missing, and what the repo cannot tell you.
These become the checks and error categories when cases are drafted (a later step).

## 1. Run the engine

```sh
observatory profile ENTRY . --json
```

`ENTRY` is the workload's `entry` from the discovery inventory. The profile repeats the
workload and adds:

- `upstream` and `callers`: who calls the entry, what each passes in (`passes`) and what each
  does with the answer (`uses`). If nothing in the repo calls it, its inputs come from outside
  and are unknown.
- `schema`: the answer's structure. Observed when the code has a Pydantic class or a JSON
  schema; inferred from the fields the code reads otherwise.
- `null_handling`: where the code checks for a missing or null answer.
- `on_bad_output`: what a malformed answer does (raises, is caught, passes through).
- `fallback`: what an `except` around the call does: another model, a default, a re-raise.
- `retries`, `side_effects`: traced through wrappers and callers.
- `unknowns`: what the repo cannot answer.

## 2. Confirm in the code

Read the cited lines. Then add what only reading can give:

- **The contract in words.** Combine the schema with the prompt's rules: which fields, which
  values are allowed, when the answer must be null or a refusal. Cite the prompt lines.
- **Which mistakes matter.** Trace each field to where it is used. A field that is stored,
  shown to a customer or acted on is high stakes; one that is logged is not. A null that the
  code turns into a default (for example 0) hides a missing answer: say so.
- **What breaks the app, not just the answer.** A malformed answer that raises with nothing
  catching it is an outage for this call. A caught error that returns a default is a silent
  wrong answer. Both are worth a check.
- **Fallbacks and retries change what is measured.** If the app retries or falls back to
  another model, a single failed call is not what the user sees. Say how that affects testing.

Do not open data folders, `.env` files or skipped paths. Do not run anything.

## 3. Present

Keep it short:

> **What `entry` must get right** (`path:line`): the fields and rules, cited.
>
> **What happens when it doesn't:** malformed answers, nulls, errors, with citations.
>
> **Checks I'd propose** (drafted later, confirmed by you): two to five, each tied to a line
> above, for example "the answer is valid JSON", "the ID matches the environment asked
> about", "a question with no match gets null".
>
> **Unknown:** the profile's unknowns, plus anything you found. Say which ones need the
> developer (for example the production model) and which need data (traffic, cost).

Then ask the developer whether to go on to defining success (step 2: `evidence.md` and
`configure.md`).
