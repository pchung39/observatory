# Observatory · Early plan

> [!NOTE]
> **This is the original plan, not a description of Observatory today.** It was written when Observatory was
> going to be a skill inside a coding agent, with its own commands. It became a local app you use in your
> browser, so the skill, the commands in section 10 and some of the other parts were never built.
> The [README](../README.md) says what it does now.
>
> Comments in the code such as `SPEC §5` point to the numbered sections below.

Status: building the private alpha · Owner: Paul Chung · Last updated: 2026-12-20

## 1. Purpose

**Observatory is an open-weight inference engineer that lives inside your coding agent.** A developer opens their repository and asks:

> Which open-weight model should handle this workload? Show me where it fails, what I can change, and whether switching is worth it.

The developer installs the Observatory skill in their coding agent (Claude Code, Codex, Cursor). Observatory then works through one workload at a time:

- it finds the app's model calls
- it builds tests from the app's own code and fixtures
- it picks justified open-weight candidates and runs controlled experiments
- it investigates failures and verifies a fix on unseen cases
- it delivers a recommendation with its limits and a repeatable test suite

**It is opinionated and honest.** It will say any of these:

- this workload suits a small open model
- your retrieval step is causing the quality problem
- keep the current model here
- there isn't enough evidence yet

**The trust rule that shapes everything:** the agent proposes, the developer confirms what "correct" means, and a deterministic, versioned engine decides what happened. The agent never grades its own guesses.

**Success:** a trustworthy answer on one real workload. A well-supported decision to keep the current model counts as success.

## 2. Scope of the alpha

- **Entry point:** a developer already calling a frontier API asks "what could I replace?" Two later entry points use the same engine:
  - *Explore:* choosing a model for something new.
  - *Optimize:* improving an existing open-weight deployment.
- **One workload per investigation.** It compares the current model with up to three hosted open-weight deployments, investigates the strongest candidate's failures, and verifies one change on a holdout.
- **The golden example** is a support app that retrieves a production deployment ID from similar log records. It exercises long context, grounding and structured extraction, and its answer key is objective. The app lives in `examples/support-logs/`.
- **Then generalize** to ticket classification and typed extraction.
- **Not in the alpha:** subjective generation, autonomous agents, self-hosting measurements.

## 3. The workflow

| Step | What the developer sees | What Observatory does |
| --- | --- | --- |
| **Discover** | "I found three model calls. This one already has useful tests." | Finds call sites, prompts, schemas, retrieval steps and fixtures. Cites file and line, and labels guesses as guesses. Never runs app code. |
| **Define success** | "Which mistakes matter? What's the traffic?" | Asks only for what the repo can't answer: quality margin, critical errors, latency limit, allowed providers, volume, spend cap. |
| **Review** ⏸ | "Here are the cases, providers, cost and the data that will leave your machine." | Shows sample payloads and exclusions. Validates labels and freezes the plan. **Waits for approval before any paid or external call.** |
| **Screen** | "Two candidates passed. One broke the output format." | Runs the same development cases on every eligible deployment. Keeps unsupported features, infrastructure errors and wrong answers apart. |
| **Investigate** ⏸ | "It often picks staging instead of production." | Groups errors with deterministic rules, shows examples, and proposes one experiment that can tell hypotheses apart. **Waits for approval.** |
| **Replay** | "Reordering fixed some cases and broke others." | Runs paired trials and reports what was fixed, what broke and what it cost. |
| **Decide** | "Pilot this deployment for these requests. Keep the current model elsewhere." | Runs the frozen finalist and the incumbent on the untouched holdout. Explains each rejection and what remains uncertain. |
| **Reuse** | "Rerun this when the prompt or provider changes." | Saves a portable plan, cases, graders, deployment versions and results. Offers an integration patch only after the decision, and only if asked. |

⏸ marks a stop that needs the developer. The first useful output is the inventory and test plan: a developer with no endpoint and no budget still gets that far.

## 4. Architecture

One local Python package (Typer, Pydantic, SQLite). TypeScript apps are inspected through discovery only; there is no second engine.

| Component | Responsibility | Deterministic? |
| --- | --- | --- |
| **Skill** (`skills/observatory/`) | Asks targeted questions, reads the repo, proposes workloads, cases, candidates and experiments, calls the CLI, explains results | No: proposes and interprets only |
| **CLI** | Validates plans, estimates cost, runs, resumes, prints JSON for the skill | Yes |
| **Runner** | Provider adapters (raw HTTP, including an offline scripted provider), bounded concurrency, budget, checkpoints, raw logs | Yes |
| **Graders** | Compare responses with independently confirmed answers; assign error categories | Yes |
| **Catalog** (`catalog/`) | Models and deployments: capabilities, providers, prices, known limits. Every fact has a source URL and a verified date. | Data, reviewed by hand |
| **Studio** (after the alpha core) | Local UI to inspect decisions and launch bounded replays through the same runner. Until then, a terminal report. | Reads the store |

The skill calls the CLI with structured arguments and reads JSON back. Every result can be reproduced after the conversation ends.

```text
skills/observatory/     SKILL.md and workflow references
src/observatory/
  cli/                  commands and JSON output
  contracts/            workload, deployment, case, trial, decision
  discovery/            find call sites and fixtures
  runner/               providers, budget, checkpoints, artifacts
  grading/              graders and error categories
  investigations/       hypothesis tests
  decisions/            constraints, uncertainty, cost, dispositions
catalog/                models and deployments with sources
examples/support-logs/  sample app, labeled cases, offline responses
tests/                  contract, integration and golden decision tests
```

## 5. Data contracts

Everything Observatory writes lives under `.observatory/` in the developer's repo. Unknown fields fail validation loudly.

| Record | Minimum fields |
| --- | --- |
| **Workload** | Source references, prompt renderer, input/output schemas, task type, required features (tools, schema output, context), traffic assumptions, critical errors |
| **Deployment** | Model and revision when known, an optional display name for reports, provider, precision, context setting, decoding parameters, price with source and date. Unverified hosting details are recorded as unknown. |
| **Case** | Stable ID, input, confirmed answer, origin (fixture, production, generated, written), group key, split (dev or holdout), tags, critical flag |
| **Trial** | Case, deployment, intervention, rendered-input hash, status, attempt number, timings, token usage, cost, raw response path, grade |
| **Decision** | Frozen constraints, shortlisted and excluded deployments with reasons, evidence IDs, confidence bounds, cost assumptions, disposition, next action |

A case file, one per workload:

```yaml
version: 1
workload: deployment-lookup
cases:
  - id: prod-basic
    group: service-checkout          # related cases share a group and a split
    split: dev                       # dev | holdout
    origin: fixture                  # fixture | production | generated | written
    critical: true
    input: {question: "What is the production deployment ID for checkout?", logs: logs/checkout.txt}
    expect:
      - {type: json_schema, schema: {type: object, required: [deployment_id]}}
      - {type: field_equals, field: deployment_id, value: dep-7f3a}
    confirmed: true                  # false: drafted by the agent, not yet reviewed
```

**Rules:**
- Only confirmed cases count toward a decision.
- A generated case counts only after the developer reviews it or a deterministic oracle checks it.
- Validation rejects duplicate case IDs, a missing workload, and any group split across dev and holdout.

**Check types:**
- `json_object`, `json_schema`, `field_equals`, `field_in`
- `exact_text`, `contains`, `regex`
- `tool_call`, `no_tool_call`, `max_output_tokens`

Checks run in order; after a failure the rest are "not run". There are no model-graded checks. A future `judge` check must be labeled as model-graded everywhere it appears.

**Error categories** come from deterministic rules and are separate from pass/fail. For the golden example they are: wrong environment, missing ID, wrong value, infrastructure failure. Each workload type defines its own.

## 6. Safeguards

- **Local first.** Discovery reads the repo and never runs it. Secrets, dependency folders and unrelated data are skipped. Raw artifacts stay in `.observatory/`, which is git-ignored.
- **Two permissions.** Reading the repo is one permission, and sending examples to a provider is another. Before a run, `plan` shows each provider, sample payloads and what will be sent. Production examples are redacted first, and only if the developer allows them.
- **Keys** come only from environment variables named in the deployment. A key in any file is refused, and auth headers are never written to disk.
- **Bounded spend.** Before each call, Observatory estimates its maximum cost from input size, output cap and price. It reserves that budget before sending, retries included, and pauses if a price is unknown. Estimates and provider-reported usage are stored separately.
- **Resumable.** State is saved before and after every call. Completed trials are keyed by plan, case, deployment, intervention and repetition, so a resume never repeats them. A call in flight during a crash is flagged for checking before any retry.
- **Every attempt is kept.** The raw request and response are saved, and failed attempts are recorded with their error, never dropped.
- **Comparable runs.** Prompt, case, grader and model versions are recorded. If a provider changes mid-run, the affected results are split.

## 7. How a recommendation is earned

**Cases.**
- Prefer sanitized production samples and existing fixtures. The skill may draft edge cases; they must be confirmed before they count.
- Stress cases used for diagnosis are kept apart from the cases that represent real traffic.
- Group related examples (same source, customer, document or template) before splitting them, then hold out an untouched set.
- The holdout's size follows from the tolerated quality loss and the critical cases it must cover. A small demo set can reveal a failure but cannot prove a replacement is safe.

**Candidates.**
1. Filter the catalog by allowed providers, data residency, required features, context and license. Record a reason for every exclusion.
2. Pick up to three distinct candidates: low cost, balanced, and stronger quality. Give one reason for each pick.
3. Probe each endpoint cheaply to confirm it really supports the request format. A model card's claim doesn't prove a provider's behavior.
4. Screen on the dev cases with the app unchanged first. Give each candidate the same tuning allowance, and label optimized variants clearly.

**Screen status per deployment** (first rule wins):
- **Rule out:** a required capability is missing, or a hard limit is exceeded.
- **Incomplete:** too many infrastructure errors to judge.
- **Retest:** results are unstable across repeats.
- **Investigate:** none of the above. The results can be trusted enough to dig into. It says nothing yet about whether the candidate is good.

There is no blended score.

**Decision.**
1. Before scoring, agree on four things: minimum quality, acceptable loss against the incumbent, critical-error rules and the latency limit. For example: at least 95% exact, at most 2 points worse, p95 under 3 s.
2. Freeze the finalist's model, prompt and retrieval changes, then run it and the incumbent on the same holdout cases.
3. Report the quality difference with a paired confidence interval, resampling grouped cases together. Report absolute quality too.
4. For rare critical failures, show counts and an upper risk bound, even when none were observed.
5. If the holdout influenced a change, collect a fresh holdout before claiming verification.

| Disposition | Requires |
| --- | --- |
| **Pilot open weights** | Meets the quality and latency limits with adequate evidence, clears the critical checks, improves the chosen goal |
| **Pilot a hybrid** | A routing rule that uses only information available before the answer passes the same checks and improves the goal |
| **Keep the incumbent** | Tested replacements fail a requirement or give no useful benefit |
| **Insufficient evidence** | Labels, sample size, provider stability or cost data can't support a choice. Say what would resolve it. |

The report names the best tested deployment for this workload, the runner-up, the rejection reasons, and the conditions that would change the answer.

**Measurement rules:**
- **Client timings** use `time.perf_counter_ns()`: time to first visible text, time to usable result, total. Reasoning is excluded from visible text and flagged.
- **Server timings** stay in separate fields. A missing value is recorded as missing, never as 0.
- **Cost per successful task** counts retries, billed reasoning tokens, fallback calls and retrieval overhead. Unpriced stays visible.
- **Latency** is compared at the same concurrency.
- **Self-hosting** figures are scenarios, not findings.

## 8. Investigations

An investigation tests one falsifiable hypothesis by changing one thing and holding the rest fixed. It never consults the answer key to rank or choose. It reports exactly what changed, and never claims a mechanism when several things changed at once.

The first one: **why does the model return a staging ID when asked for production?**

| Test | Change | Hold fixed | What it shows |
| --- | --- | --- | --- |
| Input integrity | Inspect the rendered prompt and server token count | The original request | Whether the right record reached the model; truncation is flagged |
| Position | Move the target record through five depths | Records, length, question, model, grader | Whether placement changes recall |
| Distractor | Replace similar staging records with unrelated ones | Token count, depth, question | Whether lookalikes cause the errors |
| Retrieval | Filter on metadata available from the request | Source logs, questions, grading | Whether an end-to-end fix helps; dropped records count as failures |
| Serving | Native vs. extended context setting at the same input length | Model, precision, tokens, decoding | Whether serving configuration matters; skipped if the endpoint has no control |

Later tests reuse the same shape: schema mode (prompt-only JSON vs. native), thinking on/off, provider, quantization. Each one ships with:
- a trigger and prerequisites
- a hypothesis and the change it makes
- what it holds fixed
- a cost estimate and a grader
- interpretation rules and a next step

## 9. The skill

- It never edits application code during an investigation.
- It never invents model facts; it uses the catalog and `observatory candidates`.
- It never marks a case confirmed on the developer's behalf.
- It shows `observatory plan` (requests, providers, estimated cost, data sent) and waits for approval before any run.
- It writes only under `.observatory/`.
- It explains results in the developer's terms (workloads and their success criteria), not benchmark names.

## 10. CLI

```sh
observatory init
observatory discover . --json
observatory candidates --workload deployment-lookup
observatory plan --workload deployment-lookup --budget-usd 15
observatory run --plan .observatory/plan.yaml
observatory resume --run RUN_ID
observatory investigate --run RUN_ID --test position
observatory verify --run RUN_ID --finalist VARIANT_ID
observatory report RUN_ID
```

Every command has `--json` output for the skill.

## 11. Milestones

Each milestone ends with something runnable. There are no calendar dates; the order matters more.

| # | Milestone | Done when |
| --- | --- | --- |
| 1 | **Golden example, offline** | Contracts, support-logs fixture, offline provider, exact-ID grader with error categories, paired comparison, terminal report. A clean checkout runs the whole flow with no credentials and explains a wrong-environment answer. An end-to-end test runs in CI. |
| 2 | **Real inference** | Hosted adapter, budget reservation, checkpoints, resume, cancellation, `plan` showing destinations and spend. The incumbent and one candidate run on approved examples; an interrupted run resumes without repeating calls. |
| 3 | **Model selection** | Catalog with sources, eligibility filter, capability probes, `candidates`. Given a workload and constraints, it proposes three candidates or explains the shortfall. |
| 4 | **Investigation** | Position, distractor and retrieval tests; per-case changes (fixed, broken, unchanged). A developer traces a miss, tests a hypothesis, and sees every fixed or newly broken case. |
| 5 | **Recommendation** | Holdout run, confidence intervals, cost per successful task, the four dispositions. The golden runs produce all four, including a refusal when evidence is weak. |
| 6 | **The skill** | `SKILL.md` drives discover → define → review → screen → investigate → decide with the stops. Python and TypeScript discovery fixtures. Classification and schema-plus-value graders. A second repo runs with no engine changes. |
| 7 | **Pilot and alpha** | Three developers run it on their own repos. Packaging, install instructions, a redacted example report. |

**If time slips,** cut routing simulation, extra framework adapters and polished exports. Keep the holdout, paired comparisons, budget controls and failure inspection.

**Alpha gate:**
- A new developer installs the skill and runs the offline example without credentials.
- One real Python app and one TypeScript app complete an approved investigation.
- The runner survives cancellation, rate limits and crashes without repeating trials or overspending.
- Every recommendation links to its workload, settings, cases, grader and prices.
- Tests cover all four dispositions, including an apparent winner rejected for weak evidence.
- Reports contain no credentials, and they show which examples went to which provider.

## 12. Not now

- Studio's interactive replay lab and routing-policy editor (after the alpha core)
- Autonomous agent workloads and subjective generation
- Self-hosting and quantization measurements
- Local trace capture of production or coding-agent traffic. Prototyped and parked under the git tag `capture-experiment`; revisit if pilots lack representative data.
- A hosted service, model-graded scoring by default, automatic code changes, leaderboards, fine-tuning

## 13. Competition

- **OpenRouter** ships agent skills for evals and migration. They are general-purpose and tied to OpenRouter.
- **EvalScope** has a skill, 300+ benchmarks and load testing: breadth, not decisions. A two-day experiment reusing its runner is possible in milestone 2, if it preserves per-case IDs, raw outputs, token accounting and retries.
- **Observatory's edge:**
  - tests built from the developer's app, with answers they confirmed
  - failure investigations that explain why
  - a holdout-backed decision per workload, including "keep what you have"
  - a sourced open-weight catalog
  - provider-neutral

## 14. Open questions

- Studio stack: Jinja2 pages or a React app (React would be a new toolchain)?
- How to detect workloads in TypeScript apps (Vercel AI SDK, OpenAI SDK) vs. Python?
- The default holdout size, and the default spend cap per investigation.
- When to allow a `judge` check, and how to calibrate it against confirmed cases.
