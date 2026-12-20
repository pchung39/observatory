# Observatory — Product Spec

Status: v0.1 and v0.2 in progress · Owner: Paul Chung · Last updated: 2026-12-19

## 1. Purpose

Observatory tells a developer which parts of their AI work, long agent tasks included, can move from a frontier model to an open-weight model, and which should stay. It returns a **routing map**: for each segment of their work (code area × task type × session length), a verdict of **switch, cascade, keep on frontier, or not enough evidence**, with the reason and the next step. The headline is how much of their spend can move with quality held.

**It learns the developer's workload from work they already do.** No hand-built test suite is needed to start. The developer imports their existing sessions or keeps working normally behind a recording proxy, and Observatory turns that captured work into the test.

The bar comes from a real user whose harnesses are tuned to Claude Code: *if an open-weight model does a comparable job on a long task, with real price or time savings, switching is a no-brainer.* Observatory tests exactly that bar, on the developer's own captured work.

The first-run promise: **five minutes to a savings estimate, an hour to a screen on real turns, a day to a verdict.**

Observatory is not a benchmark or a leaderboard. Public benchmarks narrow the candidate list; Observatory picks the winner for one developer's workload.

## 2. Users

| User | Question | What Observatory gives them |
| --- | --- | --- |
| Harness migrator (primary) | "If I swap the model under my agent harness, does my real work still get done, and how much do I save?" | A workload report from captured sessions, turn replay on real moments, full replay of representative sessions, and a verdict |
| App builder | "Can a smaller open model handle my single-call feature as well, and faster?" | Captured requests replayed on candidates, answers side by side, timing explained |
| Provider DevRel team | "How does our platform do on a real workload, and where does it break?" | Recipes they can rerun, with evidence |

Build every release for the harness migrator first.

## 3. Principles

1. **Start from work the developer already does.** Captured sessions and requests are the default input. Hand-written tasks are optional extras ("golden tasks").
2. **Value before effort.** Every stage produces something useful on its own, starting with a workload report that needs no model runs.
3. **Quality, speed and cost stay separate.** Never one blended score. The developer sets the bar for each before any test runs.
4. **Every number traces to evidence.** Each metric links to the captured request, the replayed response, and the check behind it.
5. **Explain, don't just measure.** When a setup is slower or fails, say why.
6. **Local and private by default.** Captures, prompts, code and keys stay on the developer's machine. Nothing is sent anywhere except to the endpoints the developer lists in a trial.
7. **Nuance must be earned.** Every per-area or per-segment claim is backed by evidence from that segment. Code structure supplies the map and the risk policy, never the verdict. Thin segments say "not enough evidence".

## 4. Glossary

| Term | Meaning |
| --- | --- |
| Baseline | The developer's current model and endpoint (for example Claude via the Anthropic API). |
| Setup | A model plus where it runs (endpoint, API format, settings). |
| Capture | Work recorded from the developer's real use: imported sessions or proxy recordings. |
| Session | One captured agent run: a first prompt, the turns that followed, and the repo state it started from (when known). |
| Turn | One captured API request and the baseline's response: the full context sent at that moment and the action the model took. |
| Workload report | A summary of captured work: sessions by type and length, token volumes, spend, and a price-only savings estimate per candidate. |
| Turn replay | Resending captured turns to a candidate and comparing its next action with the baseline's. A screen, not a verdict. |
| Full replay | Rerunning a captured session from its starting repo state and first prompt on a candidate, then judging the end result. |
| Golden task | A session (or hand-written task) promoted to a fixed test with its own check and hidden tests. |
| Parity margin | How much worse than the baseline a setup may be and still count as comparable, set before any run (for example 5 points of pass rate). |
| Parity | A setup's success rate is not worse than the baseline's by more than the margin. |
| Parity horizon | The longest session-length bucket at which a setup still meets parity. |
| Rescue setup | A composite setup that tries to close a near miss: cascade, split or retries. |
| Code area | A part of the project (module, package or directory), derived from the repo and optionally defined in `trial.yaml`. |
| Segment | Code area × task type × session length: the unit a verdict is given for. |
| Primary area | The area where a session made most of its edits; "cross-cutting" when no area has a clear majority. |
| Risk flag | An area the developer marks as high-risk (auth, billing, migrations...). It needs stronger evidence before a switch. |
| Routing map | The per-segment verdicts, plus the share of spend each covers. |
| Transform | A named, recorded change to a captured request body needed for a candidate to accept it (for example `strip_cache_control`). |

## 5. Capture

Three ways in, in order of priority.

### 5.1 Record mode (proxy) — the foundation

```bash
observatory record -- claude
```

- Starts a local proxy and launches the command with `ANTHROPIC_BASE_URL` pointed at it. Works for Claude Code, the Agent SDK, or any app using the Anthropic API.
- The proxy forwards every request to the real baseline **unchanged**, streams the response back **unchanged**, and saves the exact request body and response to the capture store.
- Before launching, `record` snapshots the working directory's git state (commit hash plus uncommitted diff) so the session can be replayed later from the same starting point.
- Adds no visible behavior change for the developer. If the proxy fails, the developer's tool must fail loudly, never silently bypass recording.
- An OpenAI-compatible proxy follows later for apps on that API.

### 5.2 Session import — the instant start

```bash
observatory import claude-code --since 14d
```

- Reads Claude Code's local session transcripts (JSONL files under `~/.claude/projects/`).
- Imported sessions feed the **workload report** right away: counts, types, lengths in turns, token volumes, spend.
- Imported transcripts may not contain full request bodies (system prompt, tool definitions), so they are not guaranteed to support turn replay. Use them for the report and for choosing sessions to full-replay. The transcript format is not a stable contract: keep the importer in one versioned adapter and test it against recorded fixtures.
- Starting repo state for imported sessions is matched from git history by timestamp when possible, and marked approximate.

### 5.3 Shadow mode — later (v1.0)

The proxy also sends each request to a candidate in the background. Only the baseline's response is returned to the developer; both are logged. Best for single-call apps.

### 5.4 Repo map

```bash
observatory map <repo>
```

- Derives code areas from the repository's directory structure (respecting `.gitignore`), with optional overrides in `trial.yaml`.
- Records which areas have tests (tested areas can be verified on replay; untested areas get weaker evidence, and reports say so).
- Suggests risk flags by name (auth, billing, payments, migrations, infra, security, crypto). Suggestions are never applied automatically; the developer confirms them in `trial.yaml`.
- Every captured turn records the paths it touched (from tool calls), and areas come from those paths. Paths outside the repo or unparseable are counted as such, never guessed.
- The repo map runs locally; code is never uploaded.

### 5.5 Capture rules

- Captures are stored locally under `~/.observatory/captures/` with owner-only file permissions.
- Keys and auth headers are never written to disk.
- Exports (reports, recipes) redact secrets and can exclude prompt text; a redacted export is marked partial.
- Replaying captured turns to a hosted candidate sends the developer's prompts and code to that provider. The CLI must say so and ask before the first replay to each new provider. Local candidates (Ollama) need no confirmation.

## 6. The decision funnel

Each stage runs only what passed the stage before, and each produces value on its own.

| Stage | Question | What runs | Output |
| --- | --- | --- | --- |
| 0. Workload | What does my work actually look like, and what could I save? | No model runs: analyze captured sessions and the repo map | Spend by code area, sessions by type and length, token volumes, price-only savings estimate per candidate |
| 1. Screen | Which setups make the same moves as my baseline on my real work? | Preflight checks, then **turn replay**: captured turns resent to each candidate | Agreement by code area, turn depth and session type; tool-call validity, speed, cost; a shortlist |
| 2. Parity test | Does the finalist finish my real sessions as well as the baseline did? | **Full replay** of a stratified sample of captured sessions (plus any golden tasks), repeated, in containers | Success rate vs. margin by area, parity horizon, cost and time per finished session, blind end-state review |
| 3. Diagnose and fix | Why did it fall short, and what would close the gap? | Failure tags from replay transcripts; priced rescue setups | The routing map: segment verdicts, reasons and next steps |

### 6.1 Turn replay rules

- A captured turn is the exact request body the baseline received. To replay it, change only the model and endpoint, then send it to the candidate.
- A setup may declare named **transforms** when a candidate rejects Anthropic-only fields (for example `strip_cache_control`, `drop_thinking`). Each transform applied is recorded in the raw log and listed in the report's method section. With none declared, replay is verbatim.
- v0.1 replays Anthropic-format captures to Anthropic-compatible endpoints only (the baseline, Ollama, Fireworks and others that support the Messages API).
- Compare the candidate's response with the baseline's recorded response:
  - **Action type:** tool call vs. text answer vs. stop.
  - **Tool choice:** same tool name.
  - **Validity:** arguments parse and match the tool's schema from the captured request.
  - **Arguments:** equivalent where it can be judged mechanically (same file path, same command); otherwise marked "differs".
  - **Speed and cost:** first-content time, total time, tokens, cost.
  - **Area:** whether the candidate's action stays in the same code area as the baseline's.
- Report agreement by **code area**, by **turn depth** (turn index within its session) and by session type. Falling agreement at deeper turns is the earliest signal of long-task decay.
- Agreement is a screen, not a verdict: a different move can still be correct. Never report turn agreement as quality. Per-area results are labeled as screen signals (holding, diverging, not enough evidence).
- Optionally replay a sample of turns to the baseline itself to measure its own agreement (the noise floor), so candidate agreement can be read against it.
- Sample turns stratified by code area, session type and depth; show the estimated cost before running.

### 6.1a Screen shortlist

- A setup is cut only on hard failures: failed preflight, or invalid or malformed tool calls above a threshold (default 5%).
- To be shortlisted it must also save something: meet the cost bar, or be faster than the baseline.
- Agreement ranks setups and is reported per area; it never cuts a setup on its own.

### 6.2 Full replay rules

- Restore the session's starting repo state into a fresh container: commit plus uncommitted diff from the snapshot.
- Give the candidate the session's first prompt, word for word, through the same harness the developer used (Claude Code headless; see section 9).
- Judge the end result three ways: the repo's own tests (as they existed after the baseline's session), any golden-task hidden tests, and the blind side-by-side review against the baseline's end state.
- Repeat each sampled session (default 3) to measure consistency.
- Sessions whose starting state is approximate or unknown are excluded from the parity number and listed separately.

### 6.3 Sampling

Group captured sessions by primary code area, by type (from the first prompt and tools used) and by length bucket (short, medium, long by API calls; defaults ≤ 10, 11–40, > 40, set in `trial.yaml`). Sample from every group so the test reflects the developer's real mix, not the easiest sessions. Each area gets a floor of `min_evidence`; risk-flagged areas are filled first; areas below the floor are reported as "not enough evidence", never silently skipped. The developer can add or remove sessions and promote any session to a golden task.

Session type defaults: `explore` (only read files), `edit` (used Edit/Write), `run` (Bash-heavy), `other`. Every session records why it got its type.

### 6.4 Verdict rules

Evaluate each candidate against the baseline using the bar in `trial.yaml`.

| Verdict | Condition |
| --- | --- |
| Switch | At parity **and** cost per finished session ≤ `cost_per_task_max` × baseline **and** wall-clock ≤ `wall_clock_max` × baseline |
| Cascade | The candidate alone misses parity, but the cascade setup (candidate first, baseline on failed check) reaches parity within the cost bar |
| Stay | At parity, but outside the cost or time bar |
| Not yet | Below parity and no rescue setup reaches parity within the cost bar |
| Incomplete | Required runs are missing or errored; show what is missing and withhold the verdict |

Verdicts are given **per segment** (code area × task type × length bucket), producing the routing map. For example: switch `tests/` and `docs/`, switch short `api/` sessions, cascade long `api/` sessions, keep `billing/` on frontier.

- **Thin segments merge upward** (segment → area → all work). A segment still below `min_evidence` gets **not enough evidence**, with what to capture next.
- **Risk-flagged areas** need parity with a stricter margin (default 0) and at least `min_evidence.sessions`; otherwise their verdict is **keep on frontier**.
- A segment's "stay" and "not yet" both read as **keep on frontier** on the map, with the reason kept.
- The headline is the routing map plus the share of spend that can move with quality held. When one candidate must be named, pick the best verdict in the order switch, cascade, stay, not yet.

### 6.5 Rescue setups

- **Cascade:** run the candidate; if its check fails, run the baseline on the same session. Cost = candidate cost on every session + baseline cost on fallbacks.
- **Split:** the baseline plans, the candidate carries out the steps. (v0.3+)
- **Retries:** up to N candidate attempts; keep the first that passes its check. Cost includes every attempt.

## 7. Architecture

One engine with three ways in: the recording proxy, the CLI and the local UI. All call the same engine, so a trial built in the browser reruns unchanged in CI.

```
observatory/
  cli.py          # observatory record | import | workload | screen | parity | report | ui
  proxy.py        # recording proxy: pass-through, streaming, capture store
  importers/      # claude_code.py (versioned transcript adapter)
  capture.py      # capture store: sessions, turns, repo snapshots
  areas.py        # repo map: code areas, path → area, tests per area, risk suggestions
  workload.py     # stage 0: segments, lengths, spend by area, savings estimate
  trial.py        # load and validate trial.yaml (Pydantic)
  adapters/       # anthropic_compat.py, openai_compat.py — one Adapter interface
  replay/         # turns.py (turn replay), sessions.py (full replay)
  preflight.py    # reachability, context window, truncation, tool support, thinking toggle
  transforms.py   # named, recorded request-body transforms for replay
  timing.py       # what is measured and when
  store.py        # SQLite + raw logs for every replay attempt
  compare.py      # how a candidate action is compared with the baseline's
  parity.py       # success rates, margins, intervals, horizon
  verdict.py      # failure tags, segment verdicts, the routing map
  report/         # Jinja templates for the HTML report and the UI
samples/
  captures/       # a small anonymized capture for tests and demos
tests/
docs/
  decisions/      # one short note per design decision
  learning-log.md
```

Stack: Python 3.11+, Typer, Pydantic, httpx (adapters and proxy), SQLite, Jinja2, jsonschema. FastAPI for the local UI (v0.4).

Adapters use raw httpx streaming, not vendor SDKs: SDKs retry silently and hide the raw bytes and the first-byte moment, which the measurement rules need.

### Adapter interface

Every endpoint is reached through one interface that yields timestamped events:

```python
class Adapter(Protocol):
    def stream(self, request: ChatRequest) -> Iterator[Event]:
        """Yield Event(kind, t_ns, data). kinds: sent, first_byte,
        first_content, tool_call, usage, server_timing, done, error."""
```

Supported API formats: Anthropic-compatible messages (first) and OpenAI-compatible chat completions. Endpoints include Ollama, Fireworks, Vast.ai, Modal or any vLLM server, and the frontier baseline.

## 8. Data formats

### trial.yaml

```yaml
name: claude-code-migration
workload:
  source: captures            # captures | import:claude-code | tasks/
  since: 14d
  buckets: {short: 10, medium: 40}   # API calls per session; above medium = long
  sample: {per_group: 3, max_sessions: 12}
areas:
  root: .                     # repo to map
  depth: 1                    # auto areas = top-level dirs; 2 for monorepos
  define:                     # optional overrides; first match wins
    - {name: billing, paths: ["src/billing/**", "src/payments/**"], risk: high}
    - {name: docs, paths: ["docs/**", "*.md"]}
  min_evidence: {turns: 30, sessions: 5}
bar:
  parity_margin: 0.05         # within 5 points of the baseline's success rate
  cost_per_task_max: 0.5      # at most half the baseline's cost per finished session
  wall_clock_max: 1.5         # at most 1.5x the baseline's time
stages:
  screen: {turns: 300, by: [depth, type]}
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
    transforms: [strip_cache_control]
  - id: cascade
    kind: cascade
    first: fireworks-qwen
    fallback: baseline
settings: {max_turns: 60, warmups: 1}
```

The bar is saved with the trial. Editing it later creates a new verdict against the same evidence and flags the change.

### Captured session (stored)

| Field | Meaning |
| --- | --- |
| session_id | Stable ID |
| source | proxy or import:claude-code (with importer version) |
| started_at, ended_at | Timestamps |
| cwd, repo_snapshot | Working directory; commit hash plus diff path, or "approximate" / "unknown" |
| first_prompt | The developer's opening message |
| turns | Ordered list of turn IDs |
| type, length_bucket | Assigned by `workload.py`, with the reason for the type |
| primary_area, area_breakdown | Main code area (or "cross-cutting") and the share of edits and reads per area |

### Captured turn (stored)

| Field | Meaning |
| --- | --- |
| turn_id, session_id, index | Position in the session (index = turn depth) |
| request_path | Exact request body as sent to the baseline (system, tools, messages) |
| response_path | Exact baseline response |
| action | Parsed: tool call (name, arguments) / text / stop |
| usage, timings | Tokens and client timings from the original call |
| paths_touched, area | Paths from the turn's tool calls with their operation (read, edit, write, search, bash), and the resulting area |
| replayable | Whether the exact request body is available (true for proxy captures, false for imports) |

### Golden task (optional, one folder per task)

```
tasks/add-export-endpoint/
  task.md        # the prompt given to the agent, word for word
  repo/          # starting files, copied fresh for every run
  check.sh       # visible check; exit 0 = pass
  hidden/        # tests the agent never sees, run after it stops
  meta.yaml      # length bucket and notes; source session if promoted
```

### Stored replay records (SQLite)

| Record | Key fields |
| --- | --- |
| Trial | name, workload source, bar, created_at, Observatory git commit |
| Setup | id, api, base_url, model, kind, transforms, resolved model ID, quantization, context window (from preflight) |
| Attempt | trial, setup, turn or session, attempt number, status, error, started_at, raw log path, transforms applied |
| TurnResult | action type match, tool match, validity, argument match, area match, timings, tokens, cost |
| SessionResult | tests passed, hidden tests passed, turns, tool errors, wall-clock, cost |
| Review | session, pair of end states, reviewer choice, note |
| Verdict | verdict per segment (area, type, length bucket) and overall, evidence count, reason, rescue setups priced, bar version |

## 9. Measurement and harness rules

- **Raw logs first.** Every replay attempt saves its exact request and response before any metric is computed. All metrics must be recomputable from raw logs.
- **Never drop a failure.** Errored and cancelled attempts are recorded with their error.
- **Client timings** use `time.perf_counter_ns()`: request sent, first byte, first non-empty content, done. Server timings are stored separately and never added to client times.
- **Warm-ups** run before measured attempts and are excluded. Record load time so cold starts are visible.
- **Order** of setups and turns is shuffled. Runs are sequential; no concurrency before v1.0.
- **Cost** comes from each provider's reported token usage × its price, including retries and fallbacks. Do not use the cost Claude Code prints for non-Anthropic models.
- **Spend from captures** is "API-equivalent" (tokens × list price). Subscription users don't pay per token, so reports say so.
- **Small samples:** reports state "on these N sessions", show spread across repeats and never rank beyond the trial.

Full replay runs Claude Code headless against each setup:

```bash
ANTHROPIC_BASE_URL=<setup url> ANTHROPIC_AUTH_TOKEN=<key> \
claude --bare -p "<session first prompt>" --output-format stream-json --verbose \
  --max-turns 60 --allowedTools "Read,Edit,Bash"
```

- `--bare` skips local hooks and MCP servers so every run sees the same harness. If the developer's real sessions depend on hooks or MCP servers, record that in the session and flag the replay as not equivalent.
- Each attempt runs inside a container on the restored repo state, with a wall-clock limit. An agent allowed to run Bash must never touch anything outside its copy.
- Save the stream-json transcript as the attempt's raw log.

## 10. Preflight checks

Run before any replay; a failing check marks the setup and explains why.

- Endpoint reachable; model ID resolves; record quantization and context window.
- **Truncation:** compare server-reported prompt tokens with the expected count for the longest captured turn in the sample. Flag any setup whose context window is smaller than captured turns need.
- **Tool calling:** one forced tool call returns a parseable call with schema-valid arguments.
- **Streaming:** content arrives in chunks; usage is reported.
- **Thinking toggle:** with thinking off, the `thinking` field is empty and content contains no reasoning or stray `</think>` tags.

## 11. Reports

**Workload report (stage 0):** where the spend goes by code area (with risk and tested flags), an area × task type grid, sessions by length bucket, turns per session, token volumes, spend over the period, and a price-only savings estimate per candidate (overall and per area) labeled clearly as "if quality held". An early routing outlook states, for example, what share of spend sits in tested, non-risk areas. Segments too small to test separately are listed.

**Trial report (stages 1–3),** one offline HTML file, in this order:

1. The routing map: verdict per segment with its evidence count and one-sentence reason, and the share of spend that can move.
2. One row per setup against the bar: success rate, parity, turn agreement, first-content time, wall-clock, cost per finished session.
3. Agreement by code area and by turn depth: where each candidate starts to diverge from the baseline.
4. Why: explanations for each setup that was slow or failed (prefill, cold start, queueing, truncation, cache effects, malformed or missing tool calls, early stop, loops, forgotten instructions).
5. Failures: each failing session, linked to its replay transcript, the baseline's original session and the check output.
6. Rescue setups, priced.
7. Method: capture source, sample, hardware, model IDs, runtime versions, settings, repeats, run order, limits.

Every number links to the captured turn or session and the replay behind it.

## 12. Releases

| Release | Scope | Acceptance test | Ships with |
| --- | --- | --- | --- |
| v0.1 Capture + screen (Jan 4) | `record` proxy with repo snapshots; `import claude-code`; repo map with areas; workload report by area with savings estimate; Anthropic-compatible adapter with transforms; preflight; turn replay with agreement by area and depth; HTML report | A developer records a day of normal work and, without help, reads where their spend goes and in which areas candidates diverge first | Study 1: "What two weeks of my Claude Code work would cost on open weights, and where the models start to disagree" |
| v0.2 Full replay + parity (Jan 14) | Session sampling stratified by area, type and length; past commits with tests as golden tasks; repo restore in containers; Claude Code headless replay; repo tests and hidden tests; repeats; parity math and horizon; cost and time per finished session | Ten captured sessions replay on the baseline and two candidates; the report states each success rate against the margin and the parity horizon | Study 2: the parity test on real captured work |
| v0.3 Diagnose + verdicts (Feb 1) | Failure tags; latency split; cascade, split and retry setups; blind review; segment verdicts and risk policy; the routing map; promote session to golden task | Readers name a failure's cause and the cheapest fix within 5 minutes | Study 3: rescuing a near miss |
| v0.4 Local UI (Feb 15) | `observatory ui`: workload view, trial setup with the bar first, progress, verdict report, blind review screen | A new user goes from import to a screen result in the UI alone in 30 minutes | Demo video |
| v1.0 Shadow + route + recipes + CI (Mar 1) | Shadow mode; routing-policy export and proxy route mode (each request goes to the setup its segment maps to); OpenAI-compatible proxy; recipe export and import; GitHub Action that fails when a setup drops below parity | A provider DevRel team reruns a recipe and gets the same verdict | A study co-published with a provider |

## 13. Non-goals

A load generator (use GuideLLM for concurrency), a public leaderboard, a hosted service with accounts, one blended score, fine-tuning, automatic hardware recommendations, uploading captures anywhere.

## 14. Open questions

- What does "a comparable job" mean to the first user? Ask him to run `record` for a few days and review his sessions together.
- Does Claude Code's local transcript include enough to replay turns, or is the proxy required? Verify against real files before building the importer beyond the workload report.
- How to match imported sessions to repo state reliably (git reflog, timestamps)?
- Argument equivalence: which tools can be compared mechanically, and which need a judge?
- Default parity margin: 5 points, or set per trial with no default?
- Confidence interval for small samples (Wilson vs. bootstrap)?
- Container runtime for replays on macOS.
- What area granularity do developers actually think in (top-level dirs, packages, features)?
- How to judge cross-cutting sessions that touch many areas?
- Default `min_evidence` per segment?
- Can route mode work with Claude Code's own subagents and model switching?
- Planning mode (post-v1.0): describe a goal, get a draft trial and eval set.