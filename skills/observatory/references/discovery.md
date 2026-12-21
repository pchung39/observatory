# Discovery protocol

Goal: a short, cited inventory of the app's model calls, one recommended workload to test
first, and a question to the developer. Nothing is run, sent or written.

## 1. Run the engine

```sh
observatory discover . --json
```

The JSON has:

- `workloads`: each one a production model call traced to the function the app calls
  (`entry`). `via` lists wrapper functions between the entry and the call. `call` holds the
  facts: provider, model, prompt, inputs, response format, downstream use of the answer,
  validation, retries and side effects. Each fact has a `value`, a `status` (observed,
  inferred, unknown), `cite` (`file:line`) and sometimes a `note`.
- `evidence`: tests that reference the entry, and data folders that were counted, not read.
- `other_calls`: calls in tests, mocks and examples. They are not workloads.
- `possible`: calls that may reach a model but could not be traced, with why.
- `skipped`: what was not read (dependencies, Observatory outputs, possible secrets, large
  files). `notes`: files that could not be parsed, or an empty result.

The engine reads Python, TypeScript and JavaScript for now. For a repo in another language, do
the same steps by reading the code yourself, and say that the facts are your reading, not
the engine's.

## 2. Confirm and fill gaps by reading the cited code

Open only the cited lines and the functions directly around them: the entry function, its
wrappers and, if needed, its callers. You may read tests that reference the entry. Do not open
skipped paths, `.observatory/`, secret files or data folders.

For each workload, check the engine's facts against the code and add what it cannot know:

- **What the call is for**, in one sentence.
- **What a correct answer looks like**: a field, a label, a value, or a refusal (for example,
  the prompt may say to answer null when nothing matches). Cite where it is defined.
- **The model at runtime.** A default in code is not the runtime model when an environment
  variable or setting can override it. Say which variable decides; never read its value.
- **What happens to the answer**: parsed, validated, stored, shown, acted on. Side effects
  (writes, messages, payments) matter: a call with side effects is riskier to test.
- **Risks worth testing**, phrased as risks, not observed failures (for example: "two records
  look alike, so a model might pick the wrong one").
- **Unknowns that need independent evidence**: provider settings in production, traffic,
  costs, the real distribution of inputs, retry and fallback behaviour outside this repo.

If you disagree with an engine fact, keep both and cite why. For a possible call, read where
the client is created if it is in the repo; otherwise keep the engine's statement of what is
unknown.

## 3. Recommend one workload to test first

Prefer the workload that best combines:

1. **A checkable answer**: structured output, a field, a label, an ID, or a clear refusal.
2. **Examples within reach**: tests with expected answers, fixtures, or data the developer
   can approve.
3. **Reproducible inputs**: built from data available offline, not live state.
4. **Few side effects**: the answer is returned or shown, not written or acted on.

Objective extraction, classification and grounded lookup fit now. Open-ended writing,
multi-step agents, and image or video generation do not fit yet: say so if that is all the
repo has. Explain the choice in two or three sentences and say what could change it. Do not
recommend migrating anything, and do not name candidate models.

## 4. Present and ask

Keep it short. Use this shape:

> I found N model call(s) in M workload(s). Nothing was run or sent.
>
> 1. **`entry`** (`path:line`): what it does in one sentence. Provider and API. Model:
>    the value and its status (for example "chosen at runtime by VAR; the code's fallback is
>    X"). Answer format: what the call requests in code (for example a JSON mode or schema
>    argument, cited) and what the prompt asks for, separately. What the code does with the
>    answer, and what happens if it is malformed.
>    Unknown: the facts that need evidence from outside the repo.
>
> I'd test `entry` first because (checkable answer, examples, reproducible inputs, side
> effects). I can test whether (one or two risks). What could change this: (for example, if
> production traffic is mostly another call).
>
> Should we use this workload for the assessment?

List tests, mocks and examples in one line ("also found 2 calls in tests, not workloads").
Mention possible calls with their reason. If nothing was found, say so plainly, say what was
read and what was skipped, and stop.
