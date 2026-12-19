Observatory
Observatory tells a developer whether they can move AI work from a frontier
model to an open-weight model: screen, parity test, diagnose, verdict.
The brief is in docs/brief.md. Read it before planning.

How we work
I am learning this domain. Explain your reasoning before you edit.
Plan first. Do not change files until I approve the plan.
Write failing tests before the implementation.
Keep each change small: one task, one commit.
Never add a dependency without asking.

Rules for the code
Python 3.11, Typer CLI, SQLite, Jinja2. Type hints everywhere.
Every attempt saves its raw request and response to runs/<trial>/raw/.
Never hide or drop a failed attempt; record it with its error.
Timings use time.perf_counter_ns() on the client side.
Server timings stay in separate fields; never add them to client times.
Commands
Tests: pytest -q
Lint: ruff check .
Sample trial: observatory run samples/screen/trial.yaml
