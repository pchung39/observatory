# Observatory | Claude Code handoff for M5 and M6

**Repository** `/Users/paulchung/Documents/observatory`  
**Reviewed** December 20, 2026 · `m5-recommendation` · `5acb1d3`  
**Goal** Help a developer answer “Can this specific model call move to an open-weight deployment, what breaks, and what evidence supports a pilot?”

## Start here, Claude Code

Read `CLAUDE.md`, `SPEC.md` and `docs/plans/m5-recommendation.md`. Check the branch, working tree and current implementations. If the repo has moved on, identify which items below are already resolved. Preserve unrelated work.

**First assignment — plan M6.1 only.** Give me a short plan for a read-only workload inventory. Show a sample result from the support-logs application, the files you propose to change, the first failing test or evaluation, and a clear definition of done. Flag M5.1 risks separately. Wait for my approval before editing. This brief describes later work for context.

After approval, follow the repo's tests-first workflow. Keep each change small. Ask before adding dependencies. Use offline fixtures for development. Do not send customer data to a provider, spend money, change the target application or deploy a model as part of this assignment.

## 1. Product and ownership

A developer opens their app in a coding agent and asks, “Which AI call should I try moving to open weights first?” Observatory should deliver a useful inventory and test plan even if the developer has no keys, no budget and no production logs.

| Owner | Responsibility |
|---|---|
| Developer | Select one workload, confirm expected behavior, identify unacceptable errors, approve destinations and budget. |
| M6 skill | Read the repo, cite evidence, identify gaps, draft cases and plans, invoke the CLI, explain the engine's findings. |
| M1–M3 engine | Validate inputs, select eligible endpoints, run paired requests, record every attempt and grade with deterministic checks. |
| M4 investigations | Change one variable, replay development cases and report fixes, regressions and limitations. Planned. |
| M5 decision engine | Quantify uncertainty, evaluate each agreed requirement and return a disposition with evidence. Implemented with known gaps below. |
| Future Studio | Display the same stored evidence and decisions. The terminal is sufficient for alpha. |

Keep the alpha focused on objective extraction, classification and grounded retrieval. A model-call replay measures the behavior covered by its inputs and checks. Claim end-to-end harness compatibility only where the relevant parsing, validation, retries and effects were actually tested. CRM writes and subjective summarization remain outside this first scope.

## 2. M6.1 — First useful skill experience

### Discovery protocol

1. Inspect only relevant source, tests and approved fixtures. Skip secrets, dependency trees, unrelated data, prior Observatory outputs and protected evaluation cases. Never execute the target application during discovery.
2. Find model calls and wrappers. Trace what builds each request and what consumes the answer. Separate production call sites from tests, mocks and examples. Deduplicate wrappers used by the same workload.
3. For every workload record the source path and line, model and runtime overrides, provider, input construction, prompt, retrieval, response format, downstream parsing, validation, retry behavior, side effects and available evidence. Mark missing facts unknown.
4. Label claims **observed**, **inferred** or **unknown**. Distinguish the configured fallback model from the actual runtime model. Never read a secret to resolve a model name.
5. Recommend one workload to **test first**, based on checkable answers, available examples, reproducible inputs and side effects. Explain the choice and what could change it. Make no migration recommendation here.
6. Present a short inventory and ask the developer to select a workload. Leave the app unchanged.

### First test fixture

Use a temporary clean copy of `examples/support-logs/app/` and its relevant log fixtures. Exclude `.observatory/`, previous runs, expected reports and evaluation keys. Keep the reference answer outside the agent's input. Compare discovery against the independently reviewed facts below. Keep these fixture-specific answers out of the shipped skill.

| Expected finding | Evidence in `examples/support-logs/app/lookup.py` |
|---|---|
| One deployment lookup workload | `lookup(question, log_path)`, lines 18–20 |
| OpenAI chat completion, runtime model uncertain | Lines 20–21 read `LOOKUP_MODEL` with fallback `frontier-model` |
| System prompt, logs and question | Lines 9–13 and 19–25 |
| JSON object requested, downstream code reads `deployment_id` | Lines 26–28 |
| No matching record or unspecified service should return null | System prompt, lines 11–12 |
| Potential staging versus production confusion | Risk to test using similar IDs, not an observed live failure |
| Missing runtime evidence | Actual provider settings, traffic, costs, production distribution and surrounding retry behavior require independent evidence |

**Example of the intended first response**

> I found one model call in `app/lookup.py`. It reads deployment logs and returns a deployment ID or null. I would test this first because a known log record gives us a checkable answer. I can test whether the model selects a staging ID or invents an ID when the record is missing. The production model is selected at runtime. Should we use this workload for the assessment?

### M6.1 acceptance checks

- [ ] A clean fixture yields the correct inventory and source citations without reading the answer key.
- [ ] An env override stays unknown at runtime. A mock call does not become another production workload.
- [ ] A repo with no supported calls gets an honest empty result. A dynamic wrapper produces a bounded uncertainty statement.
- [ ] No target-app execution, provider requests, secret values, writes or migration verdicts during discovery.
- [ ] Separate deterministic tests of any parser or validation code from a manual skill evaluation in a fresh agent session. Record what the agent actually found. A canned response does not demonstrate discovery.

## 3. How the rest of M6 should work

| Phase | Agent action | Output or stopping point |
|---|---|---|
| M6.2 · Analyze the harness | Follow one call upstream and downstream. Identify schema, null handling, validation, retry, fallback and side effects. | A workload profile with source citations and unknowns. |
| M6.3 · Collect evidence | Find existing tests, approved sanitized examples, historical input/output pairs and deterministic reference logic. Draft missing edge cases. | Coverage by source, purpose, group and split. Developer reviews labels. |
| M6.4 · Configure | Ask only for missing business constraints. Draft strict project files under the target repo's `.observatory/`. | Validated workload, incumbent and cases. Review the proposed checks and error categories. |
| M6.5 · Screen | Ask the engine for eligible deployments, probe on development inputs and show the plan. | Approval before external calls. Paired results, per-case failures, infrastructure errors, cost and latency. |
| M6.6 · Investigate | Explain a failure pattern. Propose one controlled change and its cost. | Approval before replay. Keep the baseline and changed variant distinct. Requires M4 for automated interventions. |
| M6.7 · Verify and explain | Check evidence readiness, freeze the finalist and policy, run approved independent verification, then translate the engine's disposition. | Recommendation, evidence IDs, limitations and the smallest useful next step. |

### Evidence and approval rules

- Separate **origin** (fixture, production, generated) from **purpose** (representative, diagnostic, stress). Purpose is a proposed contract extension. Keep stress results separate from traffic estimates.
- A historical answer is evidence of previous behavior. Check it against verified outcomes or developer-approved expectations. Never let the agent approve its own answer key. Leave drafted cases unconfirmed.
- Keep related examples together across splits. Ten variations of one transcript remain one underlying source. Reserve unseen groups for verification. If representative evidence is unavailable, run a diagnostic screen only and explain the limitation.
- Ask about unacceptable failures, tolerated quality loss, cost or latency objective, traffic, allowed providers, data handling and spend only when needed. Show redacted sample payloads, destinations, call counts, estimated cost and cap. Pause for approval before external requests and changed experiment scopes.
- A Gong-to-Salesforce extraction workload could check that a missing deal value stays null, a currency is preserved and a valid amount belongs to the correct opportunity. Saved transcripts or exports are optional. Live Gong and Salesforce connectors are unnecessary for this workflow.

### Skill and CLI boundary

Proposed entry point is `skills/observatory/SKILL.md`. Keep orchestration there. Add focused references for discovery, case design, experiments and interpretation as needed. Keep business rules, statistical calculations and verdicts in Python.

Existing CLI commands include `catalog sync`, `candidates`, `probe`, `plan`, `run`, `resume`, `verify` and `report`. The following is a usage sketch for an already configured project. Each line belongs to a separate reviewed step. Replace the example identifiers and budget with approved values.

```bash
observatory candidates --workload deployment-lookup
observatory plan --workload deployment-lookup --split dev --budget-usd 10
observatory run --plan .observatory/plans/PLAN_ID.yaml
observatory verify --run SCREEN_RUN_ID --finalist FINALIST_ID --budget-usd 10
observatory report VERIFY_RUN_ID
```

At the reviewed commit, `discover`, `investigate`, `assess` and general `--json` output are proposed. The skill can begin with agent-led discovery. For M6.5, expose versioned machine-readable results for plans, screens and recommendations. Include IDs, counts, limits, requirement states, reasons, evidence references and next actions. Test agreement with the terminal report. Avoid parsing presentation text or duplicating the decision logic in Markdown.

## 4. M5 — Statistical analysis and recommendations

**Question M5 answers** — Does this tested deployment or routing rule meet the developer's requirements with enough evidence to justify a pilot?

### 4.1 Inputs to the decision

Read `src/observatory/contracts/workload.py` for the current acceptance contract. This example is drawn from the offline support-logs project. The thresholds are illustrative, not universal defaults.

```yaml
acceptance:
  min_quality: 0.95
  max_loss: 0.02
  max_critical_rate: 0.05
  max_p95_ms: 3000
  goal: cost
  min_improvement: 0.20
  confidence: 0.95
```

The developer wants at least 95% quality, no more than two percentage points of loss, zero observed critical failures with an upper risk bound of at most 5%, p95 latency at most three seconds and at least 20% lower cost per successful task. Confidence is set to 95% for the statistical intervals. Cost and latency currently use point estimates.

Verification also needs a completed screening run, the incumbent, selected finalist deployments, any declared routes, confirmed holdout cases with group IDs, expected answers, critical-case flags and error categories. The runner supplies trial records, attempts, client timings, token usage and prices. Keep raw evidence linked to each decision.

### 4.2 Calculations in the current engine

| Question | Current calculation | Decision implication |
|---|---|---|
| How often is the candidate correct? | Passed cases divided by graded cases, with a Wilson interval. Infrastructure errors are separate. | The lower bound must reach `min_quality`. |
| What changed on the same inputs? | Count both pass, both fail, fixed, broken and incomplete. Difference = (fixed − broken) / comparable pairs. | A candidate can break existing functionality even when its net change is zero. List the affected IDs. |
| Could it be too much worse? | Take the outer endpoints of the Newcombe paired interval and a seeded 10,000-resample whole-group bootstrap. | The lower bound on candidate minus incumbent must reach `-max_loss`. This is the non-inferiority check. |
| Could a critical error be too frequent? | Count candidate failures on critical cases or with designated critical categories. Compute a one-sided exact binomial upper bound over graded cases. | Any observed critical failure blocks that option. With none, compare the upper bound with `max_critical_rate`. |
| Is the deployment fast enough? | Nearest-rank p95 of successful client calls at sequential concurrency. | Check `max_p95_ms` if set. Show sample size. This does not establish production load performance. |
| Does switching pay off? | Sum priced attempts including retries and failures, then divide by passed cases. For cost or latency, improvement = 1 − candidate / incumbent. For quality, use the paired difference. | Compare with `min_improvement`. Missing evidence stays unresolved. |
| Can the run be trusted? | Track incomplete comparisons, infrastructure errors, unstable repeated answers and previous holdout use. A case currently passes only when all repeats pass. | More than 10% infrastructure errors or unstable results can prevent a pilot. Show relevant denominators separately. |
| Would a hybrid work? | Select the candidate or incumbent result for each case using a predeclared rule over request inputs. Evaluate the combined outcomes. | Require the hybrid itself to meet the agreed checks. Describe it as an offline simulation. |

**Interpreting uncertainty.** For a minimum requirement, an interval fully at or above the threshold meets it. An interval wholly below it fails. An interval that straddles the threshold is uncertain. For a two-point allowable loss, a lower bound of −1.4 points clears the requirement. A range of −4.2 to +3.2 points remains uncertain. A range of −5.1 to −2.9 points fails.

**Important limit.** The grouped bootstrap currently applies to the paired difference. Absolute quality and critical risk still count individual cases. Their standard probability interpretation assumes independent cases sampled from the relevant population. The combined interval procedure needs empirical coverage checks. Display sparse or heavily clustered evidence as a limitation.

### 4.3 From requirements to a recommendation

Apply `src/observatory/decisions/disposition.py`. The skill must preserve the returned disposition even if a candidate looks appealing.

1. If the holdout is compromised or the incumbent has too many infrastructure errors, return `insufficient_evidence`.
2. If a full replacement meets all requirements, return `pilot_open_weights`.
3. Otherwise, if a predeclared hybrid meets all requirements, return `pilot_hybrid`.
4. If an option remains unresolved and has no decisive failure, return `insufficient_evidence`. Name the limiting evidence.
5. If every tested option fails at least one requirement, return `keep_current`.

Show the leading option, runner-up, each rejection, specific broken cases, limitations and what could change the answer. A leaning is advisory. A pilot still requires the developer's operational decision.

### 4.4 Worked example from the repo

See `tests/golden/verify-insufficient.txt`. These are scripted offline results. No conclusion about an actual hosted model follows from this fixture.

| Open Model B | Observed evidence | State |
|---|---|---|
| Absolute quality | 8/8 passed, interval about 68%–100% against a 95% floor | Uncertain |
| Difference from incumbent | 1 fixed, 0 broken, 8 pairs in 5 groups. +12.5 points, interval −21.5 to +47.1 | Uncertain |
| Critical failures | 0 observed, upper bound about 31% against a 5% cap under the case-level calculation | Uncertain |
| Client latency | p95 of 484 ms against a 3,000 ms ceiling | Meets |
| Cost per successful task | 86% lower against a 20% target | Meets |

**What the skill should say**

> Keep the current model for now. Open Model B passed all eight examples and was cheaper in this scripted run. With only five underlying groups, the evidence still allows a quality loss larger than your two-point limit. Collect fresh, independent examples that reflect real requests before deciding on a pilot.

The engine can suggest counts under assumed future rates. Avoid promising that a particular number will guarantee a decision. For example, 59 independent clean cases address the 5% critical-rate bound alone at 95% confidence. They do not settle the other requirements.

### 4.5 Implementation map

All paths here are relative to `src/observatory/`.

| Module | Responsibility |
|---|---|
| `contracts/workload.py`, `contracts/case.py` | Acceptance criteria, routing rules, cases, groups, checks and confirmation |
| `plan.py`, `decisions/verify.py` | Build the plan and validate finalist eligibility and holdout history |
| `grading/grade.py`, `report/terminal.py` | Deterministic grades and current repeat aggregation |
| `decisions/paired.py`, `decisions/stats.py` | Pair outcomes, compute intervals and project case counts |
| `decisions/measures.py` | Compute requirements for full deployments and simulated routes |
| `decisions/disposition.py`, `report/recommendation.py` | Decide, explain and link evidence |

## 5. M5.1 — Correctness work before relying on pilot recommendations

These three observations were reproduced on the reviewed checkout. Recheck each on the current branch. Keep each correction separate from M6.1.

| Priority | Reproduction | Required regression test and correction |
|---|---|---|
| P0 · Protect the holdout | The support-logs probe selects `reports-alias` from holdout. An ordinary holdout screen can precede verification without a spent flag. | Restrict probes and candidate selection to dev or dedicated fixtures. Track exposure by case and group across run types. Reject contaminated verification. Recognize genuinely fresh groups. |
| P0 · Preserve historical decisions | Relaxing acceptance thresholds in a temporary project changed the same report from `insufficient_evidence` to `pilot_open_weights` without new trials. | Freeze or persist all inputs and original results, including labels, routing, grader version, settings and prices. Reprinting a run must preserve its decision. Label revised assumptions as a separate analysis. Warn if older runs lack sufficient provenance. |
| P0 · Make sizing consistent | `cases_needed_loss(0, 0, 0.02)` returns 1. With independent all-pass pairs and the current 95% paired interval, the lower bound first clears −2 points at 189 pairs. | Add boundary tests at 188 and 189, plus sparse disagreement and grouped cases. Use the verification method for conditional projections or return unresolved. The 189 figure is specific to this scenario. |

Additional validation should cover critical rates of zero and one, a missing eligible denominator, sparse groups, repeated trials, provider outages and multiple finalists. Keep the last approved results reproducible. If extracting shared analysis code from `report/terminal.py`, preserve existing terminal and golden report behavior except for reviewed corrections.

## 6. Follow-on work and order

| Sequence | Scope | Exit condition |
|---|---|---|
| M6.1 alongside M5.1 | Read-only discovery and separate integrity fixes | Useful offline inventory. All three M5.1 reproductions have regression coverage before pilot use. |
| M6.2–6.5 | Harness profile, evidence, validated files and CLI integration | A second app reaches an approved development screen without custom engine changes. Test Python and TypeScript discovery. |
| M4 | Input integrity, position, distractor and metadata retrieval tests | One controlled intervention produces fixed, broken and unchanged case IDs. Only development evidence informs the change. |
| M5.2 · Proposed | Prospective power and cost planning | State expected effect, disagreement, confidence, desired power, group assumptions and budget. Estimate achievable evidence before verification. Distinguish this from projecting current rates. |
| M5.3 · Proposed | Regression limits and required workload subsets | Measure broken / (both pass + broken) on comparable cases. Report unknown for an empty denominator. Test required subsets independently and prevent an aggregate gain from hiding a critical regression. |
| M6.6–6.7 | Investigation and recommendation guidance | The skill preserves all four engine decisions, cites evidence and proposes an actionable next step. |
| M7 | Private pilots | Three developers run approved investigations. Document where missing evidence, unsupported harness behavior or usability prevented a decision. |

Do not add proposed fields such as `target_power`, `purpose`, `max_regression_rate` or `slices` to current strict project files until the contracts and tests support them. For the first verification workflow, prefer one frozen primary candidate. Prespecify any route and account for selection when testing multiple options.

Before claiming statistical reliability, simulate known pass rates, regression rates, correlation within groups and sparse failures. Measure interval coverage, erroneous pilot approvals and power. Compare results against independent reference calculations. Keep simulations separate from the deterministic golden report tests.

## 7. Reading references for implementation

- [Anthropic — A statistical approach to model evaluations](https://www.anthropic.com/research/statistical-approach-to-model-evals) covers paired comparisons, grouping, repeat variance and power.
- [Bowyer et al. — Small-sample evaluation uncertainty](https://proceedings.mlr.press/v267/bowyer25a.html) explains the limits of normal approximations for small evaluations.
- [MUSCLE — Compatible LLM evolution](https://aclanthology.org/2024.findings-emnlp.430/) motivates tracking previously correct cases that become wrong.
- [Tang et al. — Confidence intervals for small paired studies](https://pubmed.ncbi.nlm.nih.gov/16261646/) gives a statistical reference for paired binary differences.
- [Anthropic — Demystifying evals for AI agents](https://www.anthropic.com/research/demystifying-evals-for-ai-agents) distinguishes reported success from verified outcomes.
- [Zhang et al. — Slice-wise non-regression and incumbent fallback](https://arxiv.org/abs/2609.13714) is a research preprint informing the design of future checks. Its results do not validate Observatory's implementation.

**Return to the first assignment.** Present the M6.1 plan and the support-logs inventory. Keep everything else in the backlog until separately scoped.
