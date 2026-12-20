Observatory
Observatory is an open-weight inference engineer inside your coding agent:
for one workload in a developer's app, it tests open-weight candidates against
the current model, investigates failures, and recommends with evidence.
The spec is in SPEC.md. Read it before planning.

How we work
I am learning this domain. Explain your reasoning before you edit.
Plan first. Do not change files until I approve the plan.
Write failing tests before the implementation.
Keep each change small: one task, one commit.
Never add a dependency without asking.

Rules for the code
Python 3.11, Typer CLI, Pydantic, SQLite. Type hints everywhere.
Every attempt saves its raw request and response under .observatory/runs/<run_id>/raw/.
Never hide or drop a failed attempt; record it with its error.
Timings use time.perf_counter_ns() on the client side.
Server timings stay in separate fields; never add them to client times.
Graders are deterministic. The agent never grades its own guesses.
Commands
Tests: pytest -q
Lint: ruff check .
