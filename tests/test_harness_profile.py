"""The harness profile (M6.2): one workload, followed upstream and downstream, read-only."""

import json
import shutil
from pathlib import Path

import pytest

from observatory.discovery import discover, profile

SUPPORT = Path(__file__).parent.parent / "examples" / "support-logs"


def make(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return root


@pytest.fixture
def support(tmp_path: Path) -> Path:
    repo = tmp_path / "support"
    shutil.copytree(SUPPORT / "app", repo / "app")
    shutil.copytree(SUPPORT / "logs", repo / "logs")
    return repo


ORDERS = {
    "app/schemas.py": (
        "from pydantic import BaseModel\n"
        "\n"
        "\n"
        "class Order(BaseModel):\n"
        "    order_id: str\n"
        "    amount: float | None\n"
        "    currency: str\n"
    ),
    "app/extract.py": (
        "import logging\n"
        "\n"
        "from openai import OpenAI\n"
        "\n"
        "from app.schemas import Order\n"
        "\n"
        "client = OpenAI()\n"
        "\n"
        "\n"
        "def extract_order(text: str) -> Order | None:\n"
        "    try:\n"
        "        resp = client.beta.chat.completions.parse(\n"
        "            model=\"gpt-5-mini\",\n"
        "            messages=[{\"role\": \"user\", \"content\": text}],\n"
        "            response_format=Order,\n"
        "        )\n"
        "    except Exception:\n"
        "        logging.exception(\"extract failed\")\n"
        "        return None\n"
        "    return resp.choices[0].message.parsed\n"
    ),
    "app/jobs.py": (
        "from tenacity import retry, stop_after_attempt\n"
        "\n"
        "from app.db import save\n"
        "from app.extract import extract_order\n"
        "\n"
        "\n"
        "@retry(stop=stop_after_attempt(3))\n"
        "def handle(email):\n"
        "    order = extract_order(email.body)\n"
        "    if order is None:\n"
        "        return\n"
        "    save(order)\n"
    ),
    "app/db.py": "def save(order):\n    pass\n",
}

FALLBACK = {
    "app/classify.py": (
        "import openai\n"
        "from openai import OpenAI\n"
        "\n"
        "client = OpenAI()\n"
        "\n"
        "\n"
        "def classify(ticket: str) -> str:\n"
        "    messages = [{\"role\": \"user\", \"content\": ticket}]\n"
        "    try:\n"
        "        r = client.chat.completions.create(model=\"gpt-5\", messages=messages)\n"
        "    except openai.APIError:\n"
        "        r = client.chat.completions.create(model=\"gpt-5-mini\", messages=messages)\n"
        "    return r.choices[0].message.content\n"
    ),
}


# --- support-logs: a call nobody in the repo calls, whose answer is read without checks -----

def test_support_logs_profile_has_no_callers_in_the_repo(support: Path) -> None:
    p = profile(support, "lookup")
    assert p.workload.entry == "lookup" and p.workload.call.line == 20
    assert p.callers == []
    assert p.upstream.status == "unknown" and "outside this repo" in p.upstream.value


def test_support_logs_schema_is_inferred_from_the_fields_read(support: Path) -> None:
    s = profile(support, "lookup").schema_
    assert s.status == "inferred" and "deployment_id" in s.value
    assert {"app/lookup.py:26", "app/lookup.py:28"} <= set(s.cite)
    assert s.note and "no schema in code" in s.note


def test_support_logs_bad_output_raises_and_nothing_catches_it(support: Path) -> None:
    p = profile(support, "lookup")
    bad = p.on_bad_output
    assert bad.status == "observed" and "app/lookup.py:28" in bad.cite
    assert "not JSON" in bad.value and "deployment_id" in bad.value
    assert "nothing catches" in bad.value
    assert p.null_handling.value.startswith("none") and p.null_handling.status == "observed"
    assert p.fallback.value.startswith("none") and p.fallback.cite == ["app/lookup.py:20"]


def test_support_logs_unknowns_name_what_the_repo_cannot_answer(support: Path) -> None:
    unknowns = " | ".join(profile(support, "lookup").unknowns)
    assert "LOOKUP_MODEL" in unknowns and "retries" in unknowns
    assert "who calls lookup" in unknowns


# --- orders: a Pydantic schema, a caught error, a retrying caller with a side effect --------

def test_pydantic_schema_is_observed_with_its_fields(tmp_path: Path) -> None:
    s = profile(make(tmp_path / "r", ORDERS), "extract_order").schema_
    assert s.status == "observed" and s.cite == ["app/schemas.py:4-7"]
    assert s.value == "Order: order_id: str, amount: float | None, currency: str"


def test_callers_are_followed_upstream_and_downstream(tmp_path: Path) -> None:
    p = profile(make(tmp_path / "r", ORDERS), "extract_order")
    [c] = p.callers
    assert (c.path, c.line, c.function) == ("app/jobs.py", 9, "handle")
    assert c.passes.value == "text = email.body"
    assert "order is None" in c.uses.value and "save(order)" in c.uses.value
    assert p.upstream.status == "observed" and "handle (app/jobs.py:9)" in p.upstream.value


def test_null_checks_in_callers_are_found(tmp_path: Path) -> None:
    n = profile(make(tmp_path / "r", ORDERS), "extract_order").null_handling
    assert n.status == "observed" and "handle" in n.value and "is None" in n.value
    assert "app/jobs.py:10" in n.cite


def test_an_except_that_returns_a_default_is_the_fallback(tmp_path: Path) -> None:
    p = profile(make(tmp_path / "r", ORDERS), "extract_order")
    assert p.fallback.status == "observed"
    assert "returns None" in p.fallback.value and "logs" in p.fallback.value
    assert "app/extract.py:17-19" in p.fallback.cite
    assert "Order" in p.on_bad_output.value and "returns None" in p.on_bad_output.value


def test_retries_and_side_effects_are_traced_through_callers(tmp_path: Path) -> None:
    p = profile(make(tmp_path / "r", ORDERS), "extract_order")
    assert p.retries.status == "observed" and "handle" in p.retries.value
    assert p.retries.cite == ["app/jobs.py:7"]
    assert p.side_effects.status == "observed" and "save(order)" in p.side_effects.value
    assert "app/jobs.py:12" in p.side_effects.cite


# --- fallback to another model -------------------------------------------------------------

def test_a_model_called_in_an_except_is_a_fallback_not_a_workload(tmp_path: Path) -> None:
    root = make(tmp_path / "r", FALLBACK)
    inv = discover(root)
    assert [(w.entry, w.call.line) for w in inv.workloads] == [("classify", 10)]
    f = profile(root, "classify").fallback
    assert f.status == "observed" and "openai.APIError" in f.value and "gpt-5-mini" in f.value
    assert "app/classify.py:12" in f.cite


# --- contract ------------------------------------------------------------------------------

def test_an_unknown_entry_names_the_workloads_found(support: Path) -> None:
    with pytest.raises(LookupError, match="lookup"):
        profile(support, "nope")


def test_profile_is_json_and_reads_nothing_it_should_not(support: Path) -> None:
    (support / ".env").write_text("OPENAI_API_KEY=sk-secret\n")
    text = profile(support, "lookup").model_dump_json(by_alias=True)
    data = json.loads(text)
    assert data["version"] == "1" and "schema" in data
    assert "sk-secret" not in text and "dep-" not in text


def test_a_free_text_answer_is_used_as_is_even_inside_a_try(tmp_path: Path) -> None:
    bad = profile(make(tmp_path / "r", FALLBACK), "classify").on_bad_output
    assert bad.value.startswith("used as is") and "caught" not in bad.value


def test_handler_steps_are_in_line_order(tmp_path: Path) -> None:
    f = profile(make(tmp_path / "r", ORDERS), "extract_order").fallback
    assert f.value == "on Exception, logs and returns None"
