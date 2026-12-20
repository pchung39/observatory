<p align="center">
  <img src="docs/assets/observatory-icon.svg" width="120" height="120" alt="Observatory icon: an observatory dome casts a beam to a star that forks into amber (frontier) and teal (open-weight)">
</p>

<h1 align="center">Observatory</h1>

<p align="center">
  <b>Which parts of your AI work can move to an open-weight model, and which should stay on the frontier?</b><br>
  Observatory learns your workload from work you've already done, then tests candidates on it.
</p>

<p align="center">
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-3776ab">
  <img alt="Status: v0.1 in progress" src="https://img.shields.io/badge/status-v0.1%20in%20progress-f4a259">
  <img alt="Local only" src="https://img.shields.io/badge/data-stays%20local-1c2450">
</p>

---

"Should we switch to an open model?" almost never has a yes-or-no answer. The honest answer is
usually **"switch *this* kind of work, keep *that* on the frontier."** Writing tests in `tests/`:
fine on a cheap model. A subtle migration in `billing/`: probably not.

Observatory works out that split for **your** work. It doesn't use a benchmark or a hand-written
test suite. It starts from sessions you've already run, so you never build an eval set before
you see value. Its end product is a **routing map**:

```text
Routing map: claude-code-migration (on 14 days, 212 sessions)            [illustration: v0.3 goal]

  tests/, docs/, scripts/      switch to an open model      58 sessions · parity met · 71% cheaper
  ui/, api/ (short sessions)   switch to an open model      40 sessions · parity met · 68% cheaper
  api/ (long sessions)         cascade                      open model first, frontier on failure
  billing/, auth/              keep on frontier             risk-flagged · below parity
  infra/                       not enough evidence          3 sessions; capture more

  Estimated: 54% of spend can move with quality held, on these segments.
```

> **Where this is today.** Observatory is being built in the open. **Stage 0 works now:** import
> your Claude Code history, map your repo, and see where your spend goes and what candidates would
> cost. The screen (turn replay), the parity test and the routing map are next. See
> [Roadmap](#roadmap).

## Contents

- [Why Observatory](#why-observatory)
- [Quickstart: your workload in five minutes](#quickstart-your-workload-in-five-minutes)
- [How it works](#how-it-works)
- [Commands](#commands)
- [The trial file](#the-trial-file)
- [How the numbers are made](#how-the-numbers-are-made)
- [Privacy](#privacy)
- [The legacy request screen](#the-legacy-request-screen)
- [Project layout](#project-layout)
- [Roadmap](#roadmap)
- [Development](#development)

## Why Observatory

- **It starts from work you already do.** It reads the sessions already on your disk, or records
  new ones as you work. There's no test suite to write before you see anything.
- **The answer is a map, not a single verdict.** Each segment of your work (code area × task type
  × session length) gets its own answer, plus how much of your spend it covers.
- **Nuance has to be earned.** A claim about a part of your code needs evidence from that part. Thin
  data says **"not enough evidence"**. It never guesses.
- **Quality, speed and cost stay separate.** There's never one blended score. You set the bar for
  each *before* anything runs.
- **Every number traces to evidence.** Spend links to sessions, sessions to turns, and turns to
  raw logs.
- **Local and private.** Captures, code and prompts stay on your machine. Nothing is sent
  anywhere except the endpoints you list.

## Quickstart: your workload in five minutes

You need Python 3.11+, [uv](https://docs.astral.sh/uv/), and some Claude Code history on this
machine. No API keys, and no model runs.

```bash
git clone https://github.com/pchung39/observatory.git
cd observatory && uv sync

uv run observatory import claude-code --since 30d    # read your local transcripts
uv run observatory map .                             # see the repo's code areas
uv run observatory workload samples/workload/trial.yaml
open runs/observatory-workload/workload.html
```

`samples/workload/trial.yaml` analyzes this repository. To analyze your own project, copy it and
point `areas.root` at your repo. This is real output from one session building Observatory itself:

```text
workload: observatory-workload · last 30d · repo /Users/you/observatory
1 session, 189 API calls · API-equivalent spend $14.69 at baseline list prices
(subscription users don't pay per token; read this as the value of the work)
cache reads are 98% of input tokens

where the spend goes:
  (cross-cutting)                   $5.40   37%
  tests                             $2.92   20%  tests
  observatory                       $2.70   18%  tests
  (root)                            $1.88   13%
  docs                              $0.80    5%

candidates, if quality held:
  laptop                          $0.0000  saving +100%
  hosted-open-example               $2.92  saving +80%
  hosted-open-no-cache-price       $20.22  saving -38%  ! no cache price: cached input billed at full input rate

outlook (not a verdict): tested low-risk 38% · risk-flagged 0% · untested 20% · not one area 42%
```

Look at the last two candidates. **They're the same model at the same token price.** One saves
80% and the other *costs 38% more*. The only difference is whether a cache-read price is set.
Agent work is mostly cached input, so **the cache price decides your savings estimate.**
Observatory flags this; most back-of-envelope estimates miss it.

The HTML report has the full picture:
- where the spend goes, by code area, with test and risk flags
- an area × task type grid
- session lengths
- savings per candidate
- an early outlook, clearly labelled "not a verdict"
- the segments the routing map will judge
- every session

## How it works

Observatory is a funnel. Each stage runs only what passed the stage before, and each one is useful
on its own:

| Stage | Question | What runs | Status |
| --- | --- | --- | --- |
| **0. Workload** | What does my work look like, and what could I save? | Nothing: it analyzes captured sessions plus a map of your repo | ✅ **works now** |
| **1. Screen** | Which candidates make the same moves as my baseline? | **Turn replay**: real captured requests resent to each candidate, compared move by move and by turn depth | ⏳ next |
| **2. Parity test** | Does the finalist finish my real sessions as well? | **Full replay** of sampled sessions in containers, judged by the repo's own tests | planned |
| **3. Diagnose** | Why did it fall short, and what closes the gap? | Failure tags, priced rescue setups (cascade, retries), **the routing map** | planned |

### Where the data comes from

| Way in | Command | Gives you | Status |
| --- | --- | --- | --- |
| **Import** | `observatory import claude-code` | Instant history: usage, tools, files touched, timing | ✅ works |
| **Record** | `observatory record -- claude` | Every exact request and response, as sent: replayable turns | ⏳ next |
| **Shadow** | (proxy mode) | Live side-by-side for single-call apps | v1.0 |

Imported transcripts are great for the workload report, but they can't be replayed: they don't
contain the exact request. Newer Claude Code versions *almost* do. We checked, and the rebuilt
requests don't hash back to what was sent, so Observatory won't pretend
([decision 0001](docs/decisions/0001-imported-turns-not-replayable.md)). Replayable turns will come
from `record`.

### The routing map's building blocks

| Term | Meaning |
| --- | --- |
| **Baseline** | Your current model and endpoint. Everything is compared to it. |
| **Setup** | A model plus where it runs (endpoint, API format, price). |
| **Session / turn** | One agent run, and one API call within it. A turn's depth is its position in the session. |
| **Code area** | A part of your repo: a top-level folder by default, or globs you define. |
| **Segment** | Code area × task type (edit, run, explore, other) × length (short, medium, long). The unit that gets a verdict. |
| **Risk flag** | An area you mark as high-risk (auth, billing...). It needs stronger evidence before it can switch. |
| **Bar** | Your thresholds for "comparable", "cheaper" and "fast enough", fixed before anything runs. |

## Commands

| Command | What it does |
| --- | --- |
| `observatory import claude-code [--since 14d]` | Reads `~/.claude/projects/**.jsonl` into the local capture store. Safe to re-run. |
| `observatory map <repo> [--depth N] [--config trial.yaml]` | Shows code areas, file counts, languages, whether each area has tests, and suggested risk flags. |
| `observatory workload <trial.yaml> [--no-prompts]` | Stage 0 summary in the terminal, plus `runs/<trial>/workload.html`. |
| `observatory run` / `report` | The [legacy request screen](#the-legacy-request-screen). It's retired once turn replay ships. |

`import` reports what it couldn't read instead of guessing:
- **Bad lines,** with their line numbers.
- **Unknown record types,** counted. The transcript format isn't a stable contract, so that is
  your early warning of a change.
- **Local `<synthetic>` messages,** which aren't API calls.

## The trial file

One `trial.yaml` drives every stage. The workload stage reads these parts:

```yaml
name: my-migration

workload:
  source: captures            # captures | import:claude-code | proxy
  since: 30d
  buckets: {short: 10, medium: 40}     # main-thread API calls per session

areas:
  root: ../my-app             # the repo, relative to this file
  depth: 1                    # auto areas = top-level folders; 2 for monorepos
  define:                     # optional; first match wins
    - {name: billing, paths: ["src/billing/**", "src/payments/**"], risk: high}
    - {name: docs, paths: ["docs/**", "*.md"]}
  min_evidence: {turns: 30, sessions: 5}

bar:                          # set before anything runs; used from stage 1 on
  parity_margin: 0.05
  cost_per_task_max: 0.5
  wall_clock_max: 1.5

setups:
  - id: baseline
    api: anthropic
    base_url: https://api.anthropic.com
    model: claude-opus-5-5
    price: {input_per_mtok: 4, output_per_mtok: 20, cache_read_per_mtok: 0.2, cache_write_per_mtok: 5}
  - id: hosted-open
    api: anthropic
    base_url: https://your-provider.example/inference
    model: your-open-model
    price: {input_per_mtok: 0.6, output_per_mtok: 2.4, cache_read_per_mtok: 0.06}
```

Prices are USD per million tokens. A few rules:
- **The baseline needs a price,** or spend can't be computed.
- **An unpriced candidate** is listed as *unpriced*, never as free.
- **A typo in a top-level key** is an error, not something silently ignored.

> **Set candidate cache prices.** If `cache_read_per_mtok` is missing, cached input is billed at
> the full input rate. For agent workloads that can flip an 80% saving into a loss. The report warns
> you when this happens.

**Risk flags are never automatic.** `observatory map` suggests flags for folders with risky names
(auth, billing, payments, migrations, infra, security, crypto, secrets). It prints them as a
`define:` block you can paste. Nothing is flagged until you put it in your trial.

## How the numbers are made

- **Spend is API-equivalent:** reported tokens × list price. If you're on a subscription, you
  don't pay per token, so read it as the value of the work, not your bill.
- **Each call's cost goes to the code area it touched.** Calls that touched no files (plain
  answers, thinking) inherit their session's main area and are counted as *inherited*, so you can
  see how much is attributed and how much is inferred.
- **A session's main area** is where most of its edits happened (falling back to reads). It's
  **cross-cutting** if no area has 60% of them. Cross-cutting work, paths outside the repo and
  unknown paths are never forced into an area. They're reported as "not one area".
- **Files touched** come from Read, Edit, Write, Grep and Glob calls, plus a deliberately
  conservative scan of Bash commands. A missed path beats an invented one.
- **Areas only come from folders your repo actually has.** Git refs, `.git` and gitignored output
  become `(unknown)`.
- **"Has tests"** means the area contains test files, or a test elsewhere names the area or one of
  its modules (`tests/test_cli.py` → `pkg/cli.py`).
- **Task type** has an explainable rule, and every session records why it got its type:
  - **edit:** changed files
  - **run:** at least half its tool calls were Bash
  - **explore:** read or searched only
  - **other:** anything else
- **Missing usage is unpriced, never $0.** "Free" and "unknown" must never look alike.
- **Savings are price-only, "if quality held".** Tokenizers differ, so token counts on another
  model are approximate. Quality comes from stages 1–2.

## Privacy

- **Everything runs locally.**
  - `import` reads files already on your disk.
  - `map` reads your repo.
  - `workload` sends nothing anywhere.
- **The capture store** is `~/.observatory/captures/`, or `$OBSERVATORY_HOME/captures`. The folder
  is owner-only (`0700`), and so are its database and files (`0600`).
- **Auth headers, API keys and cookies are never written to disk.** API keys in trials are
  referenced by environment-variable *name* only.
- **Reports are offline HTML.** All text is escaped and nothing loads from the network.
  `--no-prompts` leaves your first prompts out of a report you want to share.
- **Replay asks first.** It will tell you, and ask once per provider, before sending your prompts
  and code to any hosted candidate. Local candidates (Ollama) are exempt.

## The legacy request screen

Before the capture-first direction, Observatory screened candidates on **hand-written cases**:
single requests graded against an `expect` value. It still works and is fully tested, and it
stays until turn replay replaces it.

<details>
<summary>How the request screen works</summary>

```bash
ollama pull qwen3:4b
export ANTHROPIC_API_KEY=...
uv run observatory run samples/screen/trial.yaml
```

- **A trial** is a `trial.yaml` with `kind: request` plus a `cases.jsonl` (`id`, `prompt`,
  `expect`, and optional `context`, `tools` and `note`).
- **Grading** has fixed rules, picked from the shape of `expect`:
  - `"abstain"`: refusal phrases
  - a JSON value: parsed and compared as data
  - anything else: whole-word contains

  `<think>` text is stripped first, and flagged if it leaks.
- **Measurement:**
  - Raw logs are written first; metrics are computed by reading them back.
  - Client timings use `perf_counter_ns()`. Server timings are stored separately.
  - Order is shuffled with a recorded seed, and repeats flag unstable cases.
- **Shortlist rule:**
  - Errors make a setup incomplete. A failing baseline means there's no shortlist.
  - More than `parity_margin` below the baseline's pass rate: cut.
  - At parity and either cheaper (cost per passed case) or faster: shortlisted.
  - Otherwise, cut with "no saving". The time bar is a ceiling, never a reason to switch.
- **Output:** every run writes an offline HTML report, `runs/<trial>/report-<run_id>.html`.

</details>

## Project layout

```text
observatory/
  cli.py                   # import | map | workload | run | report
  capture.py               # local capture store: sessions, turns, raw blobs (0700/0600)
  importers/claude_code.py # versioned Claude Code transcript importer
  areas.py                 # repo map: code areas, path → area, tests, risk suggestions
  workload.py              # stage 0: attribution, segments, spend, savings, outlook
  workload_trial.py        # the capture-first trial.yaml
  cost.py                  # usage × price, cache-aware; unknown stays unknown
  report/                  # offline HTML: workload report, screen report, shared CSS
  adapters/                # raw-httpx streaming adapters: Anthropic and OpenAI formats
  timing.py                # client timings from events; server timings kept apart
  trial.py, store.py, runners/, grading.py, summary.py   # legacy request screen
samples/
  workload/trial.yaml      # stage 0 on this repo
  screen/                  # legacy request screen sample
docs/
  decisions/               # one note per design decision
  plans/                   # implementation plans
SPEC.md                    # the product spec: funnel, routing map, rules, releases
```

## Roadmap

| Release | Scope | Status |
| --- | --- | --- |
| **v0.1 Capture + screen** | Import, repo map, workload report (spend by area, savings, outlook) | ✅ done |
| | `record` proxy with repo snapshots; preflight (incl. truncation check); turn replay with agreement by area and turn depth | ⏳ in progress |
| **v0.2 Full replay + parity** | Sampling stratified by area, type and length; container replay via Claude Code headless; repo tests and hidden tests; parity math and horizon; past commits as tasks | planned |
| **v0.3 Diagnose + verdicts** | Failure tags; cascade, split and retry setups; blind review; **segment verdicts and the routing map** | planned |
| **v0.4 Local UI** | `observatory ui`: workload view, bar-first trial setup, verdict report | planned |
| **v1.0 Shadow + route + CI** | Shadow mode; export the routing map as a policy, and a proxy **route mode** that enforces it; recipes; a GitHub Action | planned |

Observatory is deliberately **not** a load generator, a public leaderboard, a hosted service or a
single blended score. The full design, rules and open questions are in [SPEC.md](SPEC.md).

## Development

```bash
uv sync                  # install, including dev tools
uv run pytest -q         # full suite: mock transports and synthetic fixtures, no network or keys
uv run ruff check .      # lint
```

House rules:

- **Tests first.** Write a failing test, then the implementation. One task, one commit.
- **Ask before adding a dependency.** The runtime set is deliberately small: `typer`, `pydantic`,
  `pyyaml`, `httpx` and `jinja2`.
- **Never drop a failure.** Errored attempts, bad lines and unknown formats are recorded and
  reported.
- **Unknown is not zero.** A missing price, usage or timing is `None` and shows as `-`.
- **Tests never touch real data.** Use synthetic fixtures and a temporary `OBSERVATORY_HOME`.
- **Timing rules:** client timings use `perf_counter_ns()`, and server timings stay in their own
  fields.

## License

No license has been chosen yet. Until one is added, all rights are reserved by the author.
