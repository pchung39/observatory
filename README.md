<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-dark.svg">
  <img src="docs/assets/logo-light.svg" alt="" width="96">
</picture>

# Observatory

**Can an open-weight model do your frontier model's job?**<br>
Observatory finds the AI calls in your code, tests open models on them, and shows you the evidence.

[![ci](https://github.com/pchung39/observatory/actions/workflows/ci.yml/badge.svg)](https://github.com/pchung39/observatory/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-2448f0)
[![MIT license](https://img.shields.io/badge/license-MIT-2448f0)](LICENSE)

[Quick start](#quick-start) · [How it works](#how-it-works) · [What counts as a match](#what-counts-as-a-match) · [Your data](#your-data) · [Contributing](#contributing)

</div>

![The assessment page: an open model that matched the current one, beside two that are not ready](docs/assets/assessment.jpg)

<p align="center"><sub>Demo mode. The answers, prices and speeds in this picture are made up.</sub></p>

## Why

Open-weight models can cost far less than the model you use today. Public benchmarks won't tell you
whether one can do *your* job, with your prompt, your output format and your length limit.

Observatory answers that for one AI call at a time:

- **Your real call.** It copies the prompt, settings and limits from your code, and reads the answer
  the way your app does.
- **Your tests.** Write your own, or let an AI model draft them. You approve them before anything runs.
- **Fixed rules.** A program grades every answer. No model judges another.
- **Nothing hidden.** Failed calls are kept and shown, and every raw request and response is saved.

## Quick start

You need [uv](https://docs.astral.sh/uv/) and [Node.js](https://nodejs.org) 20.19 or newer.

```sh
git clone https://github.com/pchung39/observatory.git
cd observatory
uv sync
(cd web && npm ci && npm run build)
```

**Try the demo first.** It needs no keys and costs nothing:

```sh
OBSERVATORY_DEMO=1 uv run observatory
```

Your browser opens at `http://127.0.0.1:8765`. Open one of your own projects, or pick one of the
examples on the first page. Next time, your recent projects are there too. Reading the code and grading are real; the tests, model lists and
answers are made up.

**Then run it for real.** It uses [OpenRouter](https://openrouter.ai) to draft tests and to reach the
open models:

```sh
export OPENROUTER_API_KEY=...
uv run observatory
```

You see the estimated cost before each run starts.

## How it works

| Step | What happens |
| --- | --- |
| **1. Project** | Choose a folder or a GitHub URL. Observatory reads the code without running it and lists every AI call it finds, with the file and line. |
| **2. Tests** | Mistral 5 Nano drafts 10 tests for the call you pick, or you start blank and write your own. Before a draft, you see exactly what will be sent. It only goes to hosts that OpenRouter lists as not collecting your data. |
| **3. Models** | It picks up to eight cheaper open models that fit the job, big and small. You can switch any of them off. |
| **4. Run** | A quick tryout, then a final. All of them take your three most telling tests, next to the model you use now, and the run waits. You see who made the cut and why, then approve who takes the rest. |
| **5. Assessment** | Each open model is a match or not ready, with its cost, its speed and every answer to compare. |

### What matters most to you

You choose one, and right answers still come first:

| Choice | Good for | How models are compared |
| --- | --- | --- |
| **Lower cost** | Calls you make a lot | The price of a typical call |
| **Faster first word** | Chat, or anything a person watches | The wait before the first word (TTFT) |
| **Faster full answer** | Agents, JSON | That wait, plus the time to write your usual answer |
| **Better answers** | Hard or risky calls | The Intelligence Index, benchmarked by [Artificial Analysis](https://artificialanalysis.ai) |

Published prices, speeds and scores only decide who gets to try. After that, cost and speed are what
Observatory measures on your own tests. The speeds come from OpenRouter, which only shows them with
a key, so press **Refresh** on the Models page after setting yours.

### The tryout

Nobody can tell from a price list which model will do your job, so Observatory tries more of them on
fewer tests. With the three it suggests, 10 tests take 55 calls instead of 90.

- **Who gets to try:** models that did well on your tests before. Half the other places go to what
  matters most to you, and the rest are a mix of sizes.
- **The three tests** are your critical ones first, then the most different kinds of input.
- **Who it suggests:** a model is out if it misses a critical test your model got right. Of the
  rest, the three with the most tests right. On a tie, what matters most to you decides.
- **You approve the final.** The run waits after the tryout. You can read each model's answers next
  to your model's, bring one back, leave one out, or stop. Nothing more is sent until you decide, and
  you can close the page and come back to it.
- **Nothing is sent twice.** The tryout answers count towards the result.
- **Bad luck happens.** The assessment says why each model went out, and any of them can still take
  the full test. It also says when a model was in the final because you chose it.

Before the run starts, you see which companies will read your tests and the most it could cost. If
that is over your limit, the run doesn't start. If you bring back enough models to pass the limit, you
have to raise it yourself.

## What counts as a match

An open model is a **match** when all three are true:

1. It gets at least as many tests right as your current model.
2. It misses no test you marked as critical.
3. It answers every call.

Anything else is **not ready**. A match can still get something wrong that your model gets right.
Those are listed as new mistakes, so you can read them before you switch.

The assessment also shows where each model's time goes: **waiting**, **thinking** and **writing**, on
one scale. So you can see whether a model is slow because it thinks first or because it writes
slowly. Waiting covers the network, the host's queue and reading your prompt, which can't be told
apart from outside. If a host hides when thinking starts, waiting and thinking are shown as one part.
A host that sends its whole answer at once also looks like waiting.

If your current model fails most of the tests, there is no verdict: the tests need fixing first.

> [!NOTE]
> Ten tests can show a problem, but they can't rule one out. Add the cases you most fear getting
> wrong, and start with a small share of real traffic.

## What it can read

| | Finds the calls | Copies the prompt and settings |
| --- | :---: | :---: |
| **Python** | Yes | Yes |
| **TypeScript and JavaScript** | Yes | Not yet: the drafting model reconstructs the prompt and the app says so, or you paste it in |

It recognises the OpenAI, Anthropic, Google Gemini, Mistral, Cohere, Groq, Together and Ollama
libraries, plus LiteLLM in Python and the Vercel AI SDK in TypeScript.

**Listed but not testable yet:** calls whose tools can't be read from the code (built while the app
runs, run by the host, or written in TypeScript), embeddings, and plain HTTP calls in Python. If part of a request can't be copied, the app tells you which part.

## Calls that use tools

An agent works in steps: the model asks for a tool, your app runs it, and the model goes on from the
result. Observatory tests **the first step**, which is the model's first reply. It copies your tools
from the code, gives every model the same ones, and **never runs them**.

A test can ask for one of three things:

- **Calls a tool:** this tool, with the values you choose to check. Leave free text, such as a
  reason, unchecked.
- **Must not call:** a tool that would be a mistake here, such as a refund that needs approval.
- **Answers without a tool:** a plain answer, or a question back.

A tool that doesn't exist, or values the tool can't take, always fail. A match on the first step says
nothing about the later ones, so don't switch a whole agent because of it.

## Your data

Observatory runs on your computer, but testing models means sending them text:

- **Drafting tests** sends the code around the chosen call to OpenRouter. You see the exact text
  before it goes.
- **Running tests** sends your prompt and the test inputs to each model's host.
- **API keys** are read from your shell. The app shows which ones are set, never their values.
- **Results** are saved in your project under `.observatory/`. Raw requests and responses are in
  `.observatory/runs/<run_id>/raw/`, so add `.observatory/runs/` to your `.gitignore`.

## Settings

| Variable | What it does |
| --- | --- |
| `OPENROUTER_API_KEY` | Drafts tests and runs models |
| `OBSERVATORY_DEMO=1` | Demo mode. Files go to `.observatory-demo/`, apart from real results |
| `OBSERVATORY_PORT` | Uses a port other than `8765` |
| `OBSERVATORY_NO_BROWSER=1` | Doesn't open the browser at the start |

<details>
<summary><b>Calling a lab directly instead of through OpenRouter</b></summary>

<br>

Set the lab's key, then choose the direct route in the app.

| Lab | Variable |
| --- | --- |
| Alibaba Cloud (Qwen) | `DASHSCOPE_API_KEY` |
| Anthropic | `ANTHROPIC_API_KEY` |
| Cohere | `COHERE_API_KEY` |
| DeepSeek | `DEEPSEEK_API_KEY` |
| Google | `GEMINI_API_KEY` |
| Mistral | `MISTRAL_API_KEY` |
| Moonshot AI | `MOONSHOT_API_KEY` |
| OpenAI | `OPENAI_API_KEY` |
| xAI | `XAI_API_KEY` |
| Z.ai | `ZAI_API_KEY` |

</details>

## Contributing

Issues and pull requests are welcome. Please write a failing test before the change, and keep each
pull request to one thing.

```sh
uv run pytest -q          # tests: no network, no keys
uv run ruff check .       # lint
cd web && npm run dev     # frontend with live reload; run `uv run observatory` beside it
```

| Folder | What's inside |
| --- | --- |
| `src/observatory/discovery` | Finds AI calls and copies their requests, without running your code |
| `src/observatory/catalog`, `selection` | The model list, who gets to try, and who goes on to the final |
| `src/observatory/runner` | Sends the calls, times them and saves everything |
| `src/observatory/grading` | The fixed checks |
| `src/observatory/web` | The local server, the five steps and the verdict |
| `web` | The React frontend |
| `examples` | Two small apps to try it on |

## License

[MIT](LICENSE)
