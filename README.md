# Observatory

Can an open-weight model do your frontier model's job, all of it or part of it? Observatory is a
local app that finds out.

1. **Project**: point it at a folder or a GitHub URL. It reads the code without running it, finds
   every AI call and shows the harness around each one (prompt, model, parsing, retries, fallbacks)
   with file:line citations.
2. **Tests**: a frontier model drafts 12–20 tests for one call. You see exactly what is sent first,
   then edit and approve the tests.
3. **Models**: three open-weight picks from OpenRouter's live list: strongest, best value and cheapest.
4. **Run**: shows the cost first, then runs every test on every model. Each raw request and response
   is saved under `.observatory/runs/<run_id>/raw/`.
5. **Assessment**: a scoreboard (click any test to compare the answers), the cost per month, the
   speed, which parts of the job can move, and a plain bottom line. Answers are graded by fixed
   rules, never by a model.

## Run it

```sh
export OPENROUTER_API_KEY=...        # used for drafting tests and running models
uv sync
(cd web && npm install && npm run build)
uv run observatory                   # opens http://127.0.0.1:8765
```

For frontend development, run `npm run dev` in `web/`. It proxies `/api` to the server.

### Demo mode

```sh
OBSERVATORY_DEMO=1 uv run observatory
```

Try every page for free: no keys, no network, no waiting. Reading your project stays real;
drafting, the model lists and the answers are made up, and a run takes about 15 seconds.
Grading still uses the real rules. Files go to `<project>/.observatory-demo/`, apart from
real tests and runs.

## Code

- `src/observatory/discovery`: deterministic detection of AI calls and their harness (Python AST, tree-sitter for TS/JS)
- `src/observatory/selection`, `catalog`: model catalog and picks
- `src/observatory/runner`, `grading`, `cost.py`: run, time, save, grade
- `src/observatory/web`: the FastAPI app (`workspace.py` for the steps, `assess.py` for the verdict)
- `web/`: the React frontend

Tests: `uv run pytest -q` · Lint: `uv run ruff check .`

## What a test sends

Observatory copies the call from your code: the prompt (including prompt files in the project),
temperature, length limit and answer format. It also reads the answer the way your app does, for
example removing a Markdown code fence if your app does. Anything it cannot copy is named on the
Tests page and in the assessment.

Not supported yet: calls that give the model tools, embeddings, and plain HTTP calls in Python.
They are listed, but no tests are drafted for them. Prompts in TypeScript and JavaScript are
reconstructed by the drafting model, and marked as such.
