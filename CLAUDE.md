Observatory
Observatory is a local app that you use in your browser. It finds the AI calls in a
developer's code, tests open-weight models on them against the current model, and
says which ones are a match, with the evidence.
README.md says what it does today. Read it before planning.
docs/early-plan.md is the original plan. Where it differs from the README or the code, it is out of date.

How we work
I am learning this domain. Explain your reasoning before you edit.
Plan first. Do not change files until I approve the plan.
Write failing tests before the implementation.
Keep each change small: one task, one commit.
Never add a dependency without asking.

Rules for the code
Python 3.11, FastAPI, Pydantic, SQLite. The frontend in web/ is React and TypeScript. Type hints everywhere.
Every attempt saves its raw request and response under .observatory/runs/<run_id>/raw/.
Never hide or drop a failed attempt; record it with its error.
Timings use time.perf_counter_ns() on the client side.
Server timings stay in separate fields; never add them to client times.
Graders are deterministic. The agent never grades its own guesses.
Commands
Tests: pytest -q
Lint: ruff check .
