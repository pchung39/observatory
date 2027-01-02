<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-dark.svg">
  <img src="docs/assets/logo-light.svg" alt="" width="96">
</picture>

# Observatory

**Can an open-weight model do your frontier model's job?**<br>
Observatory finds the AI calls in your code, tests open models on them, and shows you the evidence.

[![ci](https://github.com/pchung39/observatory/actions/workflows/ci.yml/badge.svg)](https://github.com/pchung39/observatory/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-0d3f33)
[![MIT license](https://img.shields.io/badge/license-MIT-0d3f33)](LICENSE)

[Docs](https://readthroughput.com/observatory/intro) · [Quick start](#quick-start) · [How it works](#how-it-works) · [What counts as a match](#what-counts-as-a-match) · [Your data](#your-data) · [Contributing](#contributing)

</div>

![The assessment page. DeepSeek V4.1 Flash is a match: 10 of 10 tests right, 71 times cheaper, with no new mistakes](docs/assets/assessment.jpg)

<p align="center"><sub>Demo mode. The answers, prices and speeds in these pictures are made up.</sub></p>

Open-weight models can cost far less than the model you use today. Public benchmarks won't tell you
whether one can do *your* job, with your prompt, your output format and your length limit.
Observatory answers that for one AI call at a time:

- **Your real call.** It copies the prompt, settings and limits from your code, and reads the answer
  the way your app does.
- **Your tests.** Write your own, or let an AI model draft them. You approve them before anything runs.
- **Fixed rules.** A program grades every answer. No model judges another.
- **Nothing hidden.** Failed calls are kept and shown, and every raw request and response is saved.

It runs on your computer, in your browser.

## Quick start

You need [uv](https://docs.astral.sh/uv/) and [Node.js](https://nodejs.org) 20.19 or newer.

```sh
git clone https://github.com/pchung39/observatory.git
cd observatory
uv sync
(cd web && npm ci && npm run build)
```

On Windows, use the PowerShell commands in [Getting started](https://readthroughput.com/observatory/getting-started).

**Try the demo first.** It needs no keys and costs nothing:

```sh
OBSERVATORY_DEMO=1 uv run observatory
```

Your browser opens at `http://127.0.0.1:8765`. Open one of your own projects, or try an example. In
the demo, reading the code and grading are real. The tests, model list and answers are made up.
[Your first test](https://readthroughput.com/observatory/getting-started#first-test) walks through it,
screen by screen.

**Then run it for real.** Observatory uses [OpenRouter](https://openrouter.ai) to draft tests and to
reach the open models:

```sh
export OPENROUTER_API_KEY=...
uv run observatory
```

If your app calls a lab such as OpenAI directly, set that key too, or send everything through
OpenRouter.

Before each run you see what it should cost and the most it could cost. If that is over your limit,
the run doesn't start.

## How it works

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/assets/project.jpg" alt="The Project page: a list of AI calls, the code of one of them, and how the app uses it"><br>
      <b>1. Project</b><br>
      Choose a folder or a GitHub link. Observatory reads the code without running it, lists the AI calls it finds, and shows how your app uses each one.
    </td>
    <td width="50%" valign="top">
      <img src="docs/assets/tests.jpg" alt="The Tests page: one test, with what the app sends beside the answer a model must give"><br>
      <b>2. Tests</b><br>
      An AI model drafts 10 tests, or you write your own. Mistral 5 Nano is recommended, and you can choose another. Each has an input and a right answer. You read them one at a time, fix what is wrong, and approve them. You also confirm the model you use now, and see the exact request it will get. The Tests tab opens your saved tests again whenever you want to change them.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/assets/models.jpg" alt="The Models page: what matters most, and eight open models to try with their monthly cost"><br>
      <b>3. Models</b><br>
      Say what matters most: cost, speed or better answers. It picks up to eight cheaper open models that fit the job, and you can switch any of them off.
    </td>
    <td width="50%" valign="top">
      <img src="docs/assets/run.jpg" alt="The Run page after the tryout: which models made the cut and which did not"><br>
      <b>4. Run</b><br>
      They all take your three most telling tests, next to the model you use now. Then the run waits for you to choose who takes the rest. If a model isn't answering, you see the reason its provider gave.
    </td>
  </tr>
</table>

**5. Assessment** gives the verdict: which open models are a match, what each would cost, how fast it
answers, and every answer side by side. If a model comes in other sizes, you can test them all to find
the one that fits. For a match, it also gives you the code to try it.

<details>
<summary><b>How "what matters most" picks the models</b></summary>

<br>

You choose one. Right answers still come first.

| Choice | Good for | How models are compared |
| --- | --- | --- |
| **Lower cost** | Calls you make a lot | The price of a typical call |
| **Faster first word** | Chat and live screens | The wait before the first word (TTFT) |
| **Faster full answer** | Agents and JSON | That wait, plus the time to write your usual answer |
| **Better answers** | Hard or risky calls | The Intelligence Index, benchmarked by [Artificial Analysis](https://artificialanalysis.ai) |

Models that did well on your tests before go first. Half the other places go to what matters most to
you, and the rest are a mix of sizes, so you learn how small you can go.

Published prices, speeds and scores only decide who gets to try. After that, cost and speed are what
Observatory measures on your own tests. The speeds come from OpenRouter, which only shows them with a
key, so press **Refresh the list** on the Models page after setting yours.

</details>

<details>
<summary><b>How the tryout works</b></summary>

<br>

Nobody can tell from a price list which model will do your job, so Observatory tries more of them on
fewer tests. With eight open models and three finalists, 10 tests take 55 calls instead of 90.

- **The three tests** are your critical ones first, then the most different kinds of input.
- **Who it suggests:** a model is out if it misses a critical test your model got right. Of the rest,
  it suggests the three with the most tests right. On a tie, what matters most to you decides.
- **You approve the final.** Read each model's answers next to your model's, bring one back, leave one
  out, or stop. Nothing more is sent until you decide, and you can close the page and come back.
- **Nothing is sent twice.** The tryout answers count towards the result.
- **Bad luck happens.** The assessment says why each model went out, and any of them can still take
  the full test. It also says when a model was in the final because you chose it.

</details>

<details>
<summary><b>How it finds the right size</b></summary>

<br>

Many models come in several sizes, such as Qwen3.5 9B, 27B and 397B. When a model that took all your
tests does, one button gives the same tests to its other sizes. You see the cost first.

- **Same model, same generation.** Comparing sizes of one model is as close as you can get to testing
  size alone. Qwen3.6 or Qwen3 Coder would bring other differences with them.
- **Every size is tested.** A middle size can fail a test that a smaller one passes.
- **The right size** is a match that does best on what matters most to you. That isn't always the
  smallest: a 35B that uses 3B at a time can cost less than a 27B.
- **What broke the others.** Each size shows the kinds of test it got wrong.

Only sizes that a host on OpenRouter runs, that fit the job and that cost less than your model now can
be tested. The others are listed with the reason. Very small ones, under about 8B, are rarely hosted.

</details>

## What counts as a match

An open model is a **match** when all three are true:

1. It gets at least as many tests right as your current model.
2. It misses no critical test that your current model gets right.
3. It answers every call.

Anything else is **not ready**. A match can still get something wrong that your model gets right.
Those are listed as new mistakes, so you can read them before you switch.

![The test breakdown: every model's result on every test, with the answers to one of them](docs/assets/breakdown.jpg)

If both models miss a critical test, the assessment names it. Switching loses nothing there, but it
won't fix the mistake either.

If your current model fails most of the tests, there is no verdict: the tests need fixing first.

> [!NOTE]
> Ten tests can show a problem, but they can't rule one out. Add the cases you most fear getting
> wrong, and start with a small share of real traffic.

<details>
<summary><b>How answer time is measured</b></summary>

<br>

The assessment splits each model's time into **waiting**, **thinking** and **writing**, on one scale.
So you can see whether a model is slow because it thinks first or because it writes slowly.

Waiting covers the network, the host's queue and reading your prompt, which can't be told apart from
outside. If a host hides when thinking starts, waiting and thinking are shown as one part. A host that
sends its whole answer at once also looks like waiting.

</details>

## What it can read

| | Finds the calls | Copies the prompt and settings |
| --- | :---: | :---: |
| **Python** | Yes | Yes |
| **TypeScript and JavaScript** | Yes | Not yet. The drafting model reconstructs the prompt, or you paste it in |

It recognises the OpenAI, Anthropic, Google Gemini, Mistral, Cohere, Groq, Together and Ollama
libraries, plus LiteLLM in Python and the Vercel AI SDK in TypeScript. If part of a request can't be
copied, the app tells you which part.

**Listed but not testable yet:** embeddings, plain HTTP calls in Python, and calls whose tools can't be
read from the code (built while the app runs, run by the host, or written in TypeScript).

### Calls that use tools

An agent works in steps: the model asks for a tool, your app runs it, and the model goes on from the
result. Observatory tests **the first step**, which is the model's first reply. It copies your tools
from the code, gives every model the same ones, and **never runs them**.

| A test can ask for | For example |
| --- | --- |
| **A tool call**, with the values you choose to check | Look up order 1042 |
| **No call to a certain tool** | Don't refund before a person approves |
| **An answer without a tool** | A plain reply, or a question back |

A tool that doesn't exist, or values the tool can't take, always fail. A match on the first step says
nothing about the later ones, so don't switch a whole agent because of it.

## Your data

Observatory runs on your computer, but testing models means sending them text:

- **Drafting tests** sends the code around the chosen call through OpenRouter to the model you
  choose (Mistral 5 Nano unless you change it), only to hosts it lists as not collecting your data.
  If a model has no such host, nothing is drafted. You can read the exact text before it goes.
- **Running tests** sends your prompt and the test inputs to each model's host. You see which
  companies those are before you start.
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

Observatory calls the model you use now the way your app seems to, so its speed and behaviour match.
If that is straight to the lab, set the lab's key too, or switch to OpenRouter under **Sent to** on
the current model's page.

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
