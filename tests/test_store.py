import json
import sqlite3
from pathlib import Path

from observatory.adapters.base import Event
from observatory.store import Store, metrics_from_raw
from observatory.trial import Bar, Setup

MS = 1_000_000
BAR = Bar(parity_margin=0.05, cost_per_task_max=0.5, wall_clock_max=1.5)
SETUP = Setup(id="laptop", api="openai", base_url="http://x/v1", model="m")

OK_EVENTS = [
    Event("sent", 0),
    Event("first_byte", 10 * MS, {"status": 200}),
    Event("first_content", 50 * MS),
    Event("usage", 90 * MS, {"prompt_tokens": 7, "completion_tokens": 3}),
    Event("server_timing", 95 * MS, {"prompt_ms": 12}),
    Event("done", 100 * MS, {"text": "hi", "reasoning": "", "finish_reason": "stop"}),
]
ERR_EVENTS = [Event("sent", 0), Event("error", 5 * MS, {"message": "ConnectError: refused"})]


def new_store(tmp_path: Path) -> tuple[Store, str]:
    store = Store(tmp_path / "runs", "demo")
    run_id = store.start_run(name="demo", kind="request", bar=BAR, setups=[SETUP],
                             git_commit="abc123")
    return store, run_id


def rows(store: Store, sql: str) -> list[sqlite3.Row]:
    return store.conn.execute(sql).fetchall()


def record(store: Store, run_id: str, events: list[Event], case_id: str = "c01") -> int:
    return store.record_attempt(run_id=run_id, setup_id="laptop", case_id=case_id, repeat=1,
                                warmup=False, events=events, raw_request={"model": "m"},
                                raw_response="data: ...\n")


def test_ok_attempt_saved_with_raw_and_metrics(tmp_path: Path) -> None:
    store, run_id = new_store(tmp_path)
    aid = record(store, run_id, OK_EVENTS)

    (att,) = rows(store, "select * from attempt")
    assert att["id"] == aid
    assert att["status"] == "ok"
    assert att["error"] is None
    raw_path = Path(att["raw_path"])
    assert raw_path.is_file()
    assert raw_path.is_relative_to(tmp_path / "runs" / "demo" / "raw" / run_id)
    raw = json.loads(raw_path.read_text())
    assert raw["request"] == {"model": "m"}
    assert raw["response"] == "data: ...\n"

    (m,) = rows(store, "select * from metrics")
    assert m["first_content_ms"] == 50
    assert m["total_ms"] == 100
    assert m["prompt_tokens"] == 7
    assert m["completion_tokens"] == 3
    assert m["finish_reason"] == "stop"
    assert json.loads(m["server_timing"]) == {"prompt_ms": 12}


def test_metrics_recomputable_from_raw(tmp_path: Path) -> None:
    store, run_id = new_store(tmp_path)
    record(store, run_id, OK_EVENTS)
    (att,) = rows(store, "select * from attempt")
    (m,) = rows(store, "select * from metrics")
    again = metrics_from_raw(Path(att["raw_path"]))
    assert again["total_ms"] == m["total_ms"]
    assert again["first_content_ms"] == m["first_content_ms"]


def test_errored_attempt_is_kept_with_its_error(tmp_path: Path) -> None:
    store, run_id = new_store(tmp_path)
    record(store, run_id, ERR_EVENTS)
    (att,) = rows(store, "select * from attempt")
    assert att["status"] == "error"
    assert att["error"] == "ConnectError: refused"
    assert Path(att["raw_path"]).is_file()
    (m,) = rows(store, "select * from metrics")
    assert m["total_ms"] is None


def test_trial_and_setup_rows(tmp_path: Path) -> None:
    store, run_id = new_store(tmp_path)
    (t,) = rows(store, "select * from trial_run")
    assert t["run_id"] == run_id
    assert json.loads(t["bar"])["parity_margin"] == 0.05
    assert t["git_commit"] == "abc123"
    (s,) = rows(store, "select * from setup")
    assert (s["id"], s["model"]) == ("laptop", "m")


def test_two_runs_do_not_overwrite_raw(tmp_path: Path) -> None:
    store, run1 = new_store(tmp_path)
    run2 = store.start_run(name="demo", kind="request", bar=BAR, setups=[SETUP], git_commit=None)
    assert run1 != run2
    record(store, run1, OK_EVENTS)
    record(store, run2, OK_EVENTS)
    paths = {r["raw_path"] for r in rows(store, "select raw_path from attempt")}
    assert len(paths) == 2


def test_grade_stored_and_recomputable_from_raw(tmp_path: Path) -> None:
    from observatory.store import grade_from_raw

    store, run_id = new_store(tmp_path)
    store.record_attempt(run_id=run_id, setup_id="laptop", case_id="c01", repeat=1,
                         warmup=False, events=OK_EVENTS, raw_request={}, raw_response="",
                         expect="hi")
    (g,) = rows(store, "select * from grade")
    assert (g["passed"], g["method"], g["leaked_reasoning"]) == (1, "contains", 0)
    (att,) = rows(store, "select * from attempt")
    raw = json.loads(Path(att["raw_path"]).read_text())
    assert raw["expect"] == "hi"
    assert grade_from_raw(Path(att["raw_path"])).passed


def test_errored_attempt_graded_as_failed(tmp_path: Path) -> None:
    store, run_id = new_store(tmp_path)
    store.record_attempt(run_id=run_id, setup_id="laptop", case_id="c01", repeat=1,
                         warmup=False, events=ERR_EVENTS, raw_request={}, raw_response="",
                         expect="hi")
    (g,) = rows(store, "select * from grade")
    assert (g["passed"], g["method"]) == (0, "no_answer")


def test_no_expect_means_no_grade_row(tmp_path: Path) -> None:
    store, run_id = new_store(tmp_path)
    record(store, run_id, OK_EVENTS)
    assert rows(store, "select * from grade") == []


def test_cost_stored_and_price_in_raw(tmp_path: Path) -> None:
    from observatory.trial import Price

    store, run_id = new_store(tmp_path)
    store.record_attempt(run_id=run_id, setup_id="laptop", case_id="c01", repeat=1,
                         warmup=False, events=OK_EVENTS, raw_request={}, raw_response="",
                         price=Price(input_per_mtok=1_000_000, output_per_mtok=1_000_000))
    (m,) = rows(store, "select cost_usd from metrics")
    assert m["cost_usd"] == 10  # 7 prompt + 3 completion tokens at $1 each
    (att,) = rows(store, "select raw_path from attempt")
    raw = json.loads(Path(att["raw_path"]).read_text())
    assert raw["price"]["input_per_mtok"] == 1_000_000
    assert metrics_from_raw(Path(att["raw_path"]))["cost_usd"] == 10


def test_no_price_means_null_cost(tmp_path: Path) -> None:
    store, run_id = new_store(tmp_path)
    record(store, run_id, OK_EVENTS)
    (m,) = rows(store, "select cost_usd from metrics")
    assert m["cost_usd"] is None


def test_old_database_gets_new_columns(tmp_path: Path) -> None:
    import sqlite3 as sq

    d = tmp_path / "runs" / "demo"
    d.mkdir(parents=True)
    conn = sq.connect(d / "observatory.db")
    conn.execute("create table metrics (attempt_id integer primary key, total_ms real)")
    conn.commit()
    conn.close()
    store = Store(tmp_path / "runs", "demo")
    cols = {r[1] for r in store.conn.execute("pragma table_info(metrics)")}
    assert "cost_usd" in cols
