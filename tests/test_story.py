"""The five short lines the Project page shows for a call, written from the scan's own facts."""

import shutil
from pathlib import Path

import pytest

from observatory.web import workspace as ws

EXAMPLES = Path(__file__).parents[1] / "examples"

APP = '''import json

from openai import OpenAI
from pydantic import BaseModel

client = OpenAI()
TOOLS = [{"type": "function", "function": {"name": "find_order", "parameters": {}}}]


class Fields(BaseModel):
    order: str


def ask(messages, **extra):
    resp = client.chat.completions.create(model="gpt-4.1", messages=messages, **extra)
    return resp.choices[0].message.content


def reply(ticket, tone, name):
    return ask([{"role": "user", "content": f"{ticket} {tone} {name}"}])


def sort_ticket(ticket):
    resp = client.chat.completions.create(model="gpt-4.1", messages=[
        {"role": "system", "content": "Pick a queue."}, {"role": "user", "content": ticket}])
    return json.loads(resp.choices[0].message.content)["queue"]


def careful(ticket):
    try:
        resp = client.chat.completions.create(model="gpt-4.1", messages=[
            {"role": "system", "content": "Pick."}, {"role": "user", "content": ticket}])
        return json.loads(resp.choices[0].message.content)
    except (ValueError, KeyError):
        return None


def extract(ticket):
    resp = client.chat.completions.create(model="gpt-4.1", messages=[
        {"role": "system", "content": "Read it."}, {"role": "user", "content": ticket}])
    return Fields.model_validate_json(resp.choices[0].message.content)


def watch(ticket, out):
    with client.chat.completions.create(
            model="gpt-4.1", messages=[{"role": "user", "content": ticket}], stream=True) as s:
        for chunk in s:
            out.write(chunk.choices[0].delta.content)


def look_up(ticket):
    resp = client.chat.completions.create(
        model="gpt-4.1", messages=[{"role": "user", "content": ticket}], tools=TOOLS)
    return resp.choices[0].message


def tagline():
    resp = client.chat.completions.create(
        model="gpt-4.1", messages=[{"role": "user", "content": "One line about tea."}])
    return resp.choices[0].message.content


def main(ticket, out):
    sort_ticket(ticket)
    extract(ticket)
    reply(ticket, "warm", "Ada")
    watch(ticket, out)


def nightly(ticket):
    extract(ticket)


def weekly(ticket):
    extract(ticket)
'''


@pytest.fixture(scope="module")
def calls(tmp_path_factory: pytest.TempPathFactory) -> dict[str, dict]:
    root = tmp_path_factory.mktemp("story")
    (root / "app.py").write_text(APP)
    return {c["id"]: c for c in ws.scan(root)["calls"]}


def line(call: dict, label: str) -> str:
    step = next(s for s in call["steps"] if s["label"] == label)
    return step["lead"] + step["rest"]


def test_every_call_gets_the_same_five_lines(calls: dict[str, dict]) -> None:
    for call in calls.values():
        assert [s["label"] for s in call["steps"]] == [
            "Input", "Prompt", "Model", "Answer check", "Used by"]


def test_the_kind_says_what_comes_back(calls: dict[str, dict]) -> None:
    assert {k: c["kind"] for k, c in calls.items()} == {
        "reply": "text", "sort-ticket": "data", "careful": "data", "extract": "data",
        "watch": "text", "look-up": "tools", "tagline": "text"}


def test_a_long_list_of_inputs_is_shortened_but_kept(calls: dict[str, dict]) -> None:
    step = calls["reply"]["steps"][0]
    assert step["lead"] + step["rest"] == "ticket and 2 more from main"
    assert step["full"] == "ticket, tone, name"


def test_an_input_from_outside_the_repo_says_so(calls: dict[str, dict]) -> None:
    assert line(calls["careful"], "Input") == "ticket from outside this repo"


def test_a_fixed_prompt_has_no_inputs(calls: dict[str, dict]) -> None:
    assert line(calls["tagline"], "Input") == "No inputs"


def test_the_prompt_says_what_is_fixed_and_what_is_filled_in(calls: dict[str, dict]) -> None:
    assert line(calls["sort-ticket"], "Prompt") == "Fixed instructions plus ticket"
    assert line(calls["watch"], "Prompt") == "One message with no system prompt"


def test_an_answer_check_says_what_happens_to_a_bad_answer(calls: dict[str, dict]) -> None:
    said = {k: line(c, "Answer check") for k, c in calls.items()}
    assert said["extract"] == "Must fit its fields, or it raises an error"
    assert said["sort-ticket"] == "Must be JSON with queue, or it raises an error"
    assert said["careful"] == "Must be JSON. If not, it returns None"
    assert said["reply"] == "None found, so a bad answer is likely passed on"


def test_a_missing_check_is_marked_unsure(calls: dict[str, dict]) -> None:
    state = {k: c["steps"][3]["state"] for k, c in calls.items()}
    assert state["reply"] == "unsure" and state["extract"] == "seen"


def test_used_by_names_who_gets_the_answer(calls: dict[str, dict]) -> None:
    assert line(calls["sort-ticket"], "Used by") == "main gets the data back"
    assert line(calls["extract"], "Used by") == "main and 2 more get the data back"
    assert line(calls["careful"], "Used by") == "The caller gets the data back"
    assert line(calls["watch"], "Used by") == "Printed as it arrives"


def test_a_typescript_call_reads_the_same_way(tmp_path: Path) -> None:
    shutil.copytree(EXAMPLES / "receipts", tmp_path / "app")
    call = {c["id"]: c for c in ws.scan(tmp_path / "app")["calls"]}["extract-receipt"]
    assert call["kind"] == "data"
    assert line(call, "Input") == "text from fileExpense"
    assert line(call, "Prompt") == "Fixed instructions plus text"
    assert line(call, "Answer check") == "Must fit its fields, or it raises an error"
    assert line(call, "Used by") == "fileExpense gets the data back"


def test_a_model_chosen_while_the_app_runs_is_not_guessed(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text('''from openai import OpenAI


def ask(ticket, models):
    return OpenAI().chat.completions.create(
        model=models.get(ticket), messages=[{"role": "user", "content": ticket}])
''')
    call = ws.scan(tmp_path)["calls"][0]
    assert line(call, "Model") == "Chosen while it runs, the part you could swap"


def test_words_put_in_the_models_mouth_are_part_of_the_prompt(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text('''import anthropic

client = anthropic.Anthropic()


def plan(ticket, facts):
    msg = client.messages.create(
        model="claude-sonnet-4-5", max_tokens=100, system="Plan it.", messages=[
            {"role": "user", "content": f"{ticket} {facts}"},
            {"role": "assistant", "content": "{"}])
    return msg.content[0].text
''')
    call = ws.scan(tmp_path)["calls"][0]
    assert line(call, "Prompt") == (
        "Fixed instructions plus ticket, facts and the first words of the answer")


def test_a_caller_that_catches_a_bad_answer_is_named(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text('''import json
import logging

from openai import OpenAI


def sort_ticket(ticket):
    resp = OpenAI().chat.completions.create(
        model="gpt-4.1", messages=[{"role": "user", "content": ticket}])
    return json.loads(resp.choices[0].message.content)


def main(ticket):
    try:
        return sort_ticket(ticket)
    except ValueError:
        logging.warning("bad")
        return {}
''')
    call = ws.scan(tmp_path)["calls"][0]
    assert line(call, "Answer check") == "Must be JSON. If not, main logs and returns {}"
