<p align="center">
  <img src="docs/assets/icon.svg" width="112" height="112" alt="Observatory icon: a smiling observatory dome pointing its telescope at a star">
</p>

<h1 align="center">Observatory</h1>

<p align="center">
  <b>Can you move your AI work from a frontier model to an open-weight model?</b><br>
  Run your own cases against both, and get a straight answer backed by evidence.
</p>

<p align="center">
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-3776ab">
  <img alt="Status: v0.1 in progress" src="https://img.shields.io/badge/status-v0.1%20in%20progress-f4a259">
  <img alt="Runs locally" src="https://img.shields.io/badge/runs-locally-1c2450">
</p>

---

Public benchmarks tell you which open models are *generally* good. They can't tell you whether
**your** prompts, **your** tools and **your** quality bar survive the switch. Observatory can.

You give it the setups you're weighing (your current frontier model, plus a model on your laptop, a
hosted provider or your own GPU) and a handful of your real cases. It runs every case on every
setup, records everything, and tells you which candidates are worth a deeper test, and why the
rest were cut.

```text
Shortlist for a parity test: laptop (on these 4 cases).
  baseline: baseline - your current setup
  laptop: shortlisted - pass rate 100% vs baseline 100%; cost 0.00x meets the 0.5x bar;
          time 7.97x misses the 1.5x time ceiling
```

That one line about the laptop is the point: same quality on these cases, free to run, about 8x
slower. Whether that trade is worth it is your call, but now you're deciding from evidence instead
of a leaderboard.

## Contents

- [Why Observatory](#why-observatory)
- [Quickstart](#quickstart)
- [How it works](#how-it-works)
- [Writing a trial](#writing-a-trial)
- [What gets measured, and how](#what-gets-measured-and-how)
- [The report](#the-report)
- [Project layout](#project-layout)
- [Roadmap](#roadmap)
- [Development](#development)

## Why Observatory

- **Your cases, not a benchmark.** Every result comes from cases you wrote. Every run ends in a
  decision, not a ranking.
- **Quality, speed and cost stay separate.** There is never one blended score. You set a bar for
  each *before* the run, so you can't move the goalposts afterwards.
- **Every number traces to evidence.** Each metric links back to the attempt behind it and to the
  exact request and response bytes on disk.
- **Failures are never hidden.** A timeout, a 401 or a model that thinks until it runs out of
  tokens is recorded with its error and counted against the setup, never quietly dropped.
- **Local and private.** It runs on your machine. Prompts, outputs and keys stay there. API keys
  are read from environment variables and never written to logs.

## Quickstart

You'll need Python 3.11+, [uv](https://docs.astral.sh/uv/) and, for the sample trial,
[Ollama](https://ollama.com) with a small model pulled.

```bash
git clone https://github.com/pchung39/observatory.git
cd observatory
uv sync

ollama pull qwen3:4b                    # the local candidate in the sample
export ANTHROPIC_API_KEY=...            # the frontier baseline in the sample

uv run observatory run samples/screen/trial.yaml
```

The run prints a line per attempt as it happens, then a summary. This is real output from a run
with `repeats: 1` (Claude Opus 5.5 vs. qwen3:4b on a laptop):

```text
  laptop       c01      r1      ok     first=  6,210ms total=  6,268ms  'Canberra'  PASS: answer contains 'Canberra'
  baseline     c10      r1      ok     first=    431ms total=    486ms  '{"ok": true}'  PASS: JSON matches
  ...

setup            ok  answered  passed  errors  median first  median total      cost
baseline        4/4       4/4     4/4       0         641ms         741ms   $0.0050
laptop          4/4       4/4     4/4       0       5,556ms       5,908ms   $0.0000

Shortlist for a parity test: laptop (on these 4 cases).
  baseline: baseline - your current setup
  laptop: shortlisted - pass rate 100% vs baseline 100%; cost 0.00x meets the 0.5x bar;
          time 7.97x misses the 1.5x time ceiling

report: runs/screen-sample/report-<run_id>.html
```

With `repeats: 3` (the sample's default), a setup's line also names cases whose results changed
between repeats. Here's the same laptop model on a later run:

```text
    unstable: c10 (2/3)
```

Open the report in any browser. It's one self-contained file that works offline.

> **No API key?** The run still works. Baseline attempts fail with a 401 and are recorded as
> errors, and the report says the result is incomplete instead of guessing. You can also make a
> trial with only local setups.

To rebuild the report for the latest run (or any run) without rerunning anything:

```bash
uv run observatory report samples/screen/trial.yaml               # latest run
uv run observatory report samples/screen/trial.yaml --run-id ...  # a specific run
```

## How it works

Observatory answers one question in three stages. Each stage only runs what passed the stage
before:

| Stage | Question | Status |
| --- | --- | --- |
| **1. Screen** | Which setups are worth a real test? Short single-request cases on every setup. | **Working now** (v0.1) |
| **2. Parity test** | Does the finalist do a comparable job on my *long* agent tasks? Runs Claude Code headless against each setup, with visible and hidden checks. | Planned (v0.2) |
| **3. Diagnose** | Why did it fall short, and what would close the gap (cascade, retries)? | Planned (v0.3) |

A run flows through one path, and every arrow is a separate, tested module:

```text
trial.yaml ─► trial.py ─► runner ─► adapter ──stream of timestamped events──┐
                                                                            ▼
              report ◄─ summary.py ◄─ SQLite ◄─ store.py: raw log FIRST, then metrics,
                                                cost and grade computed by reading it back
```

### Vocabulary

| Term | Meaning |
| --- | --- |
| **Setup** | A model plus where it runs: API format, endpoint, model id, extra params, price. |
| **Baseline** | The setup you use today. Everything else is compared to it. |
| **Trial** | One comparison: a set of setups, a set of cases, and a bar. |
| **Case** | One request with an expected result. |
| **Attempt** | One run of one case on one setup. Repeats produce several attempts. |
| **Bar** | Your thresholds for "comparable", "cheaper" and "fast enough", set before the run. |
| **Shortlist** | The candidates worth a parity test: at parity, *and* saving something real. |

## Writing a trial

A trial is a YAML file plus a JSONL file of cases, kept side by side.

### `trial.yaml`

```yaml
name: screen-sample
kind: request
cases: cases.jsonl
baseline: baseline            # optional: defaults to a setup named "baseline", else the first

bar:
  parity_margin: 0.05         # candidate pass rate may trail the baseline by at most 5 points
  cost_per_task_max: 0.5      # "cheaper" means at most half the baseline's cost per passed case
  wall_clock_max: 1.5         # time ceiling: at most 1.5x the baseline's median time

setups:
  - id: baseline
    api: anthropic            # Anthropic Messages format
    base_url: https://api.anthropic.com
    model: claude-opus-5-5
    api_key_env: ANTHROPIC_API_KEY      # the *name* of the env var, never the key
    params: {output_config: {effort: low}}   # optional: extra request fields, sent as-is
    price: {input_per_mtok: 4, output_per_mtok: 20,
            cache_read_per_mtok: 0.2, cache_write_per_mtok: 5}

  - id: laptop
    api: openai               # OpenAI chat-completions format
    base_url: http://localhost:11434/v1
    model: qwen3:4b
    price: {input_per_mtok: 0, output_per_mtok: 0}

settings:
  warmups: 1                  # per setup, before measuring; stored but excluded from results
  repeats: 3                  # each case runs this many times
  max_tokens: 2048
  timeout_s: 180
  seed: 42                    # optional: fixes the shuffled order; otherwise picked and recorded
```

**Endpoints.** Two API formats cover most of the field:

- `api: openai` works with any OpenAI-compatible server: Ollama (`/v1`), vLLM, Fireworks,
  Together, llama.cpp and others.
- `api: anthropic` works with the Anthropic API and any Anthropic-compatible endpoint, including
  Ollama.

### `cases.jsonl`

One case per line:

```json
{"id": "c01", "prompt": "What is the capital of Australia? Answer in one word.", "expect": "Canberra"}
{"id": "c08", "prompt": "How long are exported files kept?", "context": [{"id": "D2", "text": "Export links expire after 24 hours."}], "expect": "abstain", "note": "D2 gives link expiry, not file retention."}
{"id": "c10", "prompt": "Reply with only the JSON object {\"ok\": true} and nothing else.", "expect": "{\"ok\": true}"}
```

- **Required fields:** `id` (unique), `prompt` and `expect`.
- **Optional fields:**
  - `context`: documents, placed in a system message
  - `tools`: OpenAI or Anthropic tool definitions
  - `note`: a free-text comment for you
- **Bad rows:** every bad row is reported with its line number in one go, so you fix them all at
  once.

**How `expect` is graded.** The rule is picked from the shape of `expect`, and every grade records
its reason:

| `expect` looks like | Passes when |
| --- | --- |
| `"abstain"` | The answer says the documents don't cover it ("do not contain", "not mentioned", ...). |
| a JSON object or array | The answer parses to equal data. Spacing and a code fence are fine; extra prose fails. |
| anything else | The answer contains it as whole words, ignoring case and punctuation (`24 hours` ≠ `124 hours`). |

Reasoning is stripped before grading. `<think>…</think>` text never counts as an answer, and when
it leaks into the visible content it's flagged.

## What gets measured, and how

- **Raw logs come first.** Before any metric exists, each attempt's exact request, response
  bytes and event stream are written to `runs/<trial>/raw/<run_id>/<setup>__<case>__r<n>.json`.
  Metrics, cost and grades are then computed by reading that file back, so every number can be
  recomputed from the raw logs.
- **Client timings** use `time.perf_counter_ns()`:
  - `first_byte`: response headers arrive
  - `first_content`: the first visible answer token (reasoning doesn't count)
  - `done`
- **Server timings stay separate.** Fields like `prompt_ms` and `predicted_ms` are stored in
  their own column and never added to client times. A time that never happened is "none", never
  0. A 0 would look like an impossibly fast response.
- **Adapters use raw HTTP (`httpx`) instead of vendor SDKs.** SDKs retry failed requests
  silently, and a hidden retry looks like one slow success. They also hide the bytes and the
  first-byte moment.
- **Cost** is the provider's reported token usage × the setup's price. Cached input is priced
  separately. No price means *unknown* (shown as `-`), never $0. The bar compares **cost per
  passed case**, because a cheap model that fails still costs money.
- **Order** is shuffled per repeat across all (setup, case) pairs, so time drift (server
  warm-up, load on your laptop) spreads across setups instead of landing on one. The seed is
  recorded.
- **Repeats** expose luck. A case that passes on some repeats and fails on others is flagged
  *unstable*. In the sample, a 4B model's JSON case went fail → pass → pass across repeats, so a
  single run of it would have been a coin flip.

### The shortlist rule

For each candidate, compared against the baseline:

1. **Any errored attempt → `incomplete`.** It isn't judged until it runs cleanly. If the
   **baseline** has errors, there's no shortlist at all, because there's nothing reliable to
   compare against.
2. **Pass rate below the baseline by more than `parity_margin` → `cut`.**
3. **At parity *and* a real saving → `shortlisted`.** "A real saving" means it meets the cost bar,
   or its median time is faster than the baseline's.
4. **At parity but no saving → `cut`.** The time bar is a *ceiling*: being "only 1.4x slower" at the
   same cost isn't a reason to switch.

## The report

`observatory run` writes `runs/<trial>/report-<run_id>.html` at the end of every run. It contains:

1. **The headline:** the shortlist, or why there isn't one yet.
2. **Setups against the bar:** pass rate and its range across repeats, gap to the baseline,
   answered and errors, median first-content and total time, cost total, cost per pass, and time
   and cost ratios.
3. **Per case:** a case × setup grid of `passed/attempts`, with unstable cases flagged.
4. **Why each setup was kept or cut,** in one sentence.
5. **Failures:** every failed or errored attempt with what happened and a link to its raw log.
6. **All attempts,** and the **method**: models, endpoints, params, prices, settings, seed and
   commit.

Every number links down to the attempts behind it. Model output is HTML-escaped, so a model can't
inject markup into your report, and nothing loads from the network.

You can also query everything directly:

```bash
sqlite3 runs/screen-sample/observatory.db \
  "select setup_id, case_id, repeat, status, error from attempt where warmup = 0"
```

## Project layout

```text
observatory/
  cli.py                 # observatory run | report
  trial.py               # load + validate trial.yaml and cases.jsonl (Pydantic)
  adapters/
    base.py              # Event, ChatRequest, the Adapter protocol
    openai_compat.py     # OpenAI-style SSE streaming
    anthropic_compat.py  # Anthropic-style SSE streaming
  runners/request.py     # warm-ups, repeats, shuffled order; failures become recorded attempts
  timing.py              # client timings from events (server timings never mixed in)
  grading.py             # fixed-rule grading of answers against expect
  cost.py                # usage x price, cache-aware; unknown stays unknown
  store.py               # SQLite + raw logs; metrics/grades recomputed from raw
  summary.py             # per-setup stats, spread across repeats, the shortlist
  report/                # Jinja2 template for the offline HTML report
samples/screen/          # a runnable sample trial
tests/                   # pytest suite; no network needed
SPEC.md                  # the full product spec and roadmap
```

## Roadmap

| Release | Scope | |
| --- | --- | --- |
| **v0.1 Screen** | CLI, both adapters, request trials, grading, cost, repeats with shuffled order, store, HTML report | ✅ done |
| | Tool-call fidelity check, preflight (reachability, truncation, thinking toggle, tool support), resume | ⏳ next |
| **v0.2 Parity test** | Task folders, containerized workspaces, Claude Code headless runner, visible + hidden checks, parity math, cost and time per finished task | planned |
| **v0.3 Diagnose + verdicts** | Failure tags, latency breakdown, cascade/retry rescue setups, blind review, switch / cascade / stay / not-yet verdicts | planned |
| **v0.4 Local UI** | `observatory ui`: set the bar, watch progress, read the verdict | planned |
| **v1.0 Recipes + CI** | Shareable recipes; a GitHub Action that fails when a setup drops below parity | planned |

Observatory is deliberately **not** a load generator (use GuideLLM for concurrency), a public
leaderboard, a hosted service, or a single blended score. See [SPEC.md](SPEC.md) for the full
design and open questions.

## Development

```bash
uv sync                  # install, including dev tools
uv run pytest -q         # the full suite; uses mock transports, no network or keys
uv run ruff check .      # lint
```

House rules for contributions:

- **Write a failing test first, then the implementation.** One task, one commit.
- **Ask before adding a dependency.** The runtime set is deliberately small: `typer`, `pydantic`,
  `pyyaml`, `httpx` and `jinja2`.
- **Never drop a failed attempt.** Record it with its error.
- **Keep the timing rules:** client timings use `perf_counter_ns()`, and server timings stay in
  their own fields.
- **Adapters:** a new endpoint format means a new adapter that yields the same `Event` stream. It
  must never raise for endpoint failures; it emits an `error` event instead.

## License

No license has been chosen yet. Until one is added, all rights are reserved by the author.
