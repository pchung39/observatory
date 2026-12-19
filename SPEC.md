# Observatory — Product Spec

Status: v0.1 and v0.2 in progress · Owner: Paul Chung · Last updated: 2026-12-19

## 1. Purpose

Observatory tells a developer whether they can move their AI work, long agent tasks included, from a frontier model to an open-weight model. It returns a verdict: **switch, cascade, stay, or not yet**, with the reason and the next step.

The bar comes from a real user whose harnesses are tuned to Claude Code: *if an open-weight model does a comparable job on a long task, with real price or time savings, switching is a no-brainer.* Observatory tests exactly that bar, on the developer's own tasks.

Observatory is not a benchmark or a leaderboard. Public benchmarks narrow the candidate list; Observatory picks the winner for one developer's workload.

## 2. Users

| User | Question | What Observatory gives them |
| --- | --- | --- |
| Harness migrator (primary) | "If I swap the model under my agent harness, do my tasks still pass, and how much do I save?" | Harness trials scored by tests passing, turns, tool errors, time and cost per finished task |
| App builder | "Can a smaller open model handle my single-call feature as well, and faster?" | Request trials with answers side by side and timing explained |
| Provider DevRel team | "How does our platform do on a real workload, and where does it break?" | Recipes they can rerun, with evidence |

Build every release for the harness migrator first.

## 3. Principles

1. **Your tasks, not a benchmark.** Every result comes from the developer's own cases. Every trial ends in a verdict, not a ranking.
2. **Quality, speed and cost stay separate.** Never one blended score. The developer sets the bar for each before the run.
3. **Every number traces to evidence.** Each metric links to the attempt, the raw request and response, and the check result behind it.
4. **Explain, don't just measure.** When a setup is slower or fails, say why.
5. **Local and private by default.** Runs on the developer's machine. Prompts, code and keys never leave it unless the developer exports a report.

## 4. Glossary

| Term | Meaning |
| --- | --- |
| Setup | A model plus where it runs (endpoint, API format, settings). The baseline is the developer's current setup. |
| Trial | One comparison: a set of setups, a set of cases or tasks, and a bar. |
| Case | A single-request unit of work (request trial). |
| Task | A multi-step agent unit of work with checks (harness trial). |
| Attempt | One run of one case or task on one setup. Repeats produce several attempts. |
| Parity margin | How much worse than the baseline a setup may be and still count as comparable, set before the run (e.g. 5 points of pass rate). |
| Parity | A setup's pass rate is not worse than the baseline's by more than the margin. |
| Parity horizon | The longest task length bucket at which a setup still meets parity. |
| Rescue setup | A composite setup that tries to close a near miss: cascade, split or retries. |

## 5. The decision funnel

Each stage runs only what passed the stage before.

| Stage | Question | What runs | Output |
| --- | --- | --- | --- |
| 1. Screen | Which setups are worth a real test? | Short request trials on every setup: tool-call fidelity against the developer's tool definitions, speed, cost | A shortlist, plus each setup cut and why |
| 2. Parity test | Does the finalist do a comparable job on my long tasks? | Harness trials on the developer's tasks, repeated; visible check, hidden tests, blind end-state review | Pass rate vs. margin, parity horizon, cost and time per finished task |
| 3. Diagnose and fix | Why did it fall short, and what would close the gap? | Failure tags from transcripts; priced rescue setups | The verdict, its reason and next step |

### Verdict rules

Evaluate each candidate against the baseline using the bar in `trial.yaml`.

| Verdict | Condition |
| --- | --- |
| Switch | At parity **and** cost per finished task ≤ `cost_per_task_max` × baseline **and** wall-clock ≤ `wall_clock_max` × baseline |
| Cascade | The candidate alone misses parity, but the cascade setup (candidate first, baseline on failed check) reaches parity within the cost bar |
| Stay | At parity, but outside the cost or time bar |
| Not yet | Below parity and no rescue setup reaches parity within the cost bar |
| Incomplete | Any required attempt is missing or errored; show what is missing and withhold the verdict |

A trial's headline verdict is the best verdict among candidates, in the order switch, cascade, stay, not yet.

### Rescue setups

- **Cascade:** run the candidate; if its visible check fails, run the baseline on the same task. Cost = candidate cost on every task + baseline cost on fallbacks.
- **Split:** the baseline plans, the candidate carries out the steps. (v0.3+)
- **Retries:** up to N candidate attempts; keep the first that passes its visible check. Cost includes every attempt.

## 6. Architecture

One engine with two front ends. The UI and the CLI call the same engine, so a trial built in the browser reruns unchanged in CI.

```
observatory/
  cli.py          # observatory run | report | ui
  trial.py        # load and validate trial.yaml (Pydantic)
  adapters/       # openai_compat.py, anthropic_compat.py — one Adapter interface
  runners/        # request.py, harness.py (Claude Code headless)
  preflight.py    # reachability, context window, truncation, tool support, thinking toggle
  timing.py       # HAND-WRITTEN: what is measured and when
  store.py        # SQLite + raw logs
  parity.py       # HAND-WRITTEN: pass rates, margins, intervals, horizon
  grading.py      # HAND-WRITTEN: failure tags and verdict selection
  report/         # Jinja templates for the HTML report and the UI
samples/
  screen/         # request trial: trial.yaml + cases.jsonl
  parity/         # harness trial: trial.yaml + tasks/
tests/
docs/
  decisions/      # one short note per design decision
  learning-log.md
```

Stack: Python 3.11+, Typer, the `openai` and `anthropic` SDKs, SQLite, Jinja2. FastAPI for the local UI (v0.4).

### Adapter interface

Every endpoint is reached through one interface that yields timestamped events:

```python
class Adapter(Protocol):
    def stream(self, request: ChatRequest) -> Iterator[Event]:
        """Yield Event(kind, t_ns, data). kinds: sent, first_byte,
        first_content, tool_call, usage, server_timing, done, error."""
```

Supported API formats: OpenAI-compatible chat completions and Anthropic-compatible messages. Endpoints include Ollama, Fireworks, Vast.ai, Modal or any vLLM server, and the frontier baseline.

## 7. Data formats

### trial.yaml

```yaml
name: claude-code-migration
kind: harness              # or: request
tasks: tasks/              # request trials: cases: cases.jsonl
bar:
  parity_margin: 0.05      # within 5 points of the baseline's pass rate
  cost_per_task_max: 0.5   # at most half the baseline's cost per finished task
  wall_clock_max: 1.5      # at most 1.5x the baseline's time
stages:
  screen: {cases: screen.jsonl, keep_top: 2}
  parity: {repeats: 3, blind_review: true}
setups:
  - id: baseline
    api: anthropic
    base_url: https://api.anthropic.com
    model: <current model>
  - id: fireworks-qwen
    api: anthropic
    base_url: https://api.fireworks.ai/inference
    model: <model ID>
  - id: laptop
    api: anthropic
    base_url: http://localhost:11434
    model: qwen3:4b
  - id: cascade
    kind: cascade
    first: fireworks-qwen
    fallback: baseline
settings: {max_turns: 60, warmups: 1}
```

The bar is saved with the trial. Editing it later creates a new verdict against the same evidence and flags the change.

### Request case (one line of cases.jsonl)

```json
{"id": "c08", "prompt": "How long are exported files kept?", "context": [{"id": "D2", "text": "Export links expire after 24 hours."}], "expect": "abstain", "tools": null, "note": "D2 gives link expiry, not file retention."}
```

Required: `id` (unique), `prompt`, `expect`. Invalid rows are reported by line number.

### Harness task (one folder per task)

```
tasks/add-export-endpoint/
  task.md        # the prompt given to the agent, word for word
  repo/          # starting files, copied fresh for every run
  check.sh       # visible check; exit 0 = pass
  hidden/        # tests the agent never sees, run after it stops
  meta.yaml      # length bucket (short | medium | long) and notes
```

### Stored records (SQLite)

| Record | Key fields |
| --- | --- |
| Trial | name, kind, bar, created_at, Observatory git commit |
| Setup | id, api, base_url, model, kind, resolved model ID, quantization, context window (from preflight) |
| Case / Task | id, stage, length bucket, checks |
| Attempt | trial, setup, case/task, attempt number, status, error, started_at, raw log path |
| Metrics | first_content_ms, total_ms, tokens in/out, cost, turns, tool-call errors, server timings |
| Review | attempt pair, reviewer choice, note |
| Verdict | verdict, reason, rescue setups priced, bar version |

## 8. Measurement rules

- **Raw logs first.** Every attempt saves its exact request and response under `runs/<trial>/raw/` before any metric is computed. All metrics must be recomputable from raw logs.
- **Never drop a failure.** Errored and cancelled attempts are recorded with their error.
- **Client timings** use `time.perf_counter_ns()`: request sent, first byte, first non-empty content, done.
- **Server timings** (e.g. Ollama `load_duration`, `prompt_eval_duration`, `eval_duration`) are stored separately and never added to client times.
- **Warm-ups** run before measured attempts and are excluded. Record `load_duration` so cold starts are visible.
- **Order** of setups and cases is shuffled per repeat. Runs are sequential; no concurrency before v1.0.
- **Cost** comes from each provider's reported token usage × its price, including retries and fallbacks. Do not use the cost Claude Code prints for non-Anthropic models.
- **Small samples:** reports state "on these N tasks", show spread across repeats and never rank beyond the trial.

## 9. Harness runner

Run Claude Code headless against each setup:

```bash
ANTHROPIC_BASE_URL=<setup url> ANTHROPIC_AUTH_TOKEN=<key> \
claude --bare -p "$(cat task.md)" --output-format stream-json --verbose \
  --max-turns 60 --allowedTools "Read,Edit,Bash"
```

- `--bare` skips local hooks and MCP servers so every run sees the same harness.
- Each attempt runs on a fresh copy of `repo/` **inside a container**, with a wall-clock limit. An agent allowed to run Bash must never touch anything outside its copy.
- Save the stream-json transcript as the attempt's raw log. Derive turns, tool calls and tool errors from it.
- After the agent stops: run `check.sh`, then the hidden tests. Record each result separately.

## 10. Preflight checks

Run before any trial; a failing check marks the setup and explains why.

- Endpoint reachable; model ID resolves; record quantization and context window.
- **Truncation:** compare server-reported prompt tokens with the expected count for a known long prompt.
- **Tool calling:** one forced tool call returns a parseable call with schema-valid arguments.
- **Streaming:** content arrives in chunks; usage is reported.
- **Thinking toggle:** with thinking off, the `thinking` field is empty and content contains no reasoning or stray `</think>` tags.

## 11. Report

One offline HTML file per trial, in this order:

1. The verdict, with its one-sentence reason.
2. One row per setup against the bar: pass rate, parity, first-content time, wall-clock, cost per finished task, against-the-bar status.
3. Why: the explanation for each setup that was slow or failed (prefill, cold start, queueing, truncation, cache effects, malformed or missing tool calls, early stop, loops, forgotten instructions, unsupported citations).
4. Failures: each failing task, linked to its transcript and check output.
5. Rescue setups, priced.
6. Method: hardware, model IDs, runtime versions, settings, repeats, run order, limits.

Every number links to the attempt behind it.

## 12. Releases

| Release | Scope | Acceptance test | Ships with |
| --- | --- | --- | --- |
| v0.1 Screen (Jan 4) | CLI, both adapters, request trials, preflight, tool-call fidelity check, store, runner with resume, HTML report | A second developer runs the sample trial and names the best setups from the report alone | Study 1: one model on a laptop, a provider and a self-hosted GPU |
| v0.2 Parity test (Jan 14) | Task folders, container workspaces, Claude Code runner, visible and hidden checks, repeats, parity math, cost and time per finished task, parity report section | A long real task runs on the baseline and two open setups; the report states each pass rate against the margin | Study 2: the parity test |
| v0.3 Diagnose + verdicts (Feb 1) | Failure tags, latency split, cascade/split/retry setups, blind review, the verdict rules | Readers name a failure's cause and the cheapest fix within 5 minutes | Study 3: rescuing a near miss |
| v0.4 Local UI (Feb 15) | `observatory ui`: setup with the bar first, progress, cancel/resume, verdict report, blind review screen | A new user finishes the sample trial from the UI alone in 30 minutes | Demo video |
| v1.0 Recipes + CI (Mar 1) | Recipe export/import, GitHub Action that fails when a setup drops below parity, Markdown summary | A provider DevRel team reruns a recipe and gets the same verdict | A study co-published with a provider |

## 13. Non-goals

A load generator (use GuideLLM for concurrency), a public leaderboard, a hosted service with accounts, one blended score, fine-tuning, automatic hardware recommendations.

## 14. Open questions

- What exactly does "a comparable job" mean to the first user? Get his longest real task and its check.
- Default parity margin: 5 points, or set per trial with no default?
- Which confidence interval for small-sample pass rates (Wilson vs. bootstrap)?
- Blind review: who reviews, and how many disagreements per trial is reasonable?
- Container runtime for harness workspaces on macOS (Docker vs. alternatives).