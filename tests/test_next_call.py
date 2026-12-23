"""The one next step: a call to paste that sends what the tests sent, or the one thing to do."""

import ast

from observatory.web import workspace as ws
from observatory.web.assess import _next
from observatory.web.snippet import call_code

BODY = {"model": "org/open-1", "messages": [{"role": "user", "content": "secret ticket"}],
        "stream": True, "stream_options": {"include_usage": True}, "max_tokens": 200,
        "temperature": 0, "response_format": {"type": "json_object"},
        "provider": {"order": ["hostly"], "allow_fallbacks": False}}


def _code(language: str, body: dict = BODY, **more: object) -> str:
    args = {"base_url": "https://openrouter.ai/api/v1", "key_env": "OPENROUTER_API_KEY",
            "roles": ["system", "user"]} | more
    return call_code(language, body, **args)  # type: ignore[arg-type]


def _kwargs(code: str) -> dict[str, ast.expr]:
    call = next(n for n in ast.walk(ast.parse(code)) if isinstance(n, ast.Call)
                and getattr(n.func, "attr", "") == "create")
    return {k.arg: k.value for k in call.keywords if k.arg}


def test_the_python_call_is_valid_and_sends_what_the_test_sent() -> None:
    kw = _kwargs(_code("python"))
    sent = {k: ast.literal_eval(v) for k, v in kw.items() if k != "messages"}
    assert sent == {"model": "org/open-1", "max_tokens": 200, "temperature": 0,
                    "response_format": {"type": "json_object"},
                    "extra_body": {"provider": {"order": ["hostly"], "allow_fallbacks": False}}}


def test_the_call_names_the_key_and_leaves_the_test_input_out() -> None:
    for language in ("python", "typescript"):
        code = _code(language)
        assert "OPENROUTER_API_KEY" in code and "https://openrouter.ai/api/v1" in code
        assert "secret ticket" not in code and "stream" not in code


def test_the_messages_keep_the_apps_own_shape() -> None:
    messages = _kwargs(_code("python", roles=["user", "assistant"]))["messages"]
    assert isinstance(messages, ast.List)
    roles = [ast.literal_eval(m.values[0]) for m in messages.elts if isinstance(m, ast.Dict)]
    assert roles == ["user", "assistant"]


def test_long_settings_and_odd_text_still_parse() -> None:
    schema = {"type": "json_schema", "json_schema": {"name": "x", "strict": None, "schema": {
        "type": "object", "properties": {f"field_{i}": {"type": "string", "description":
                                         'say "hi"\n# não'} for i in range(4)}}}}
    kw = _kwargs(_code("python", BODY | {"response_format": schema}))
    assert ast.literal_eval(kw["response_format"]) == schema


def test_the_typescript_call_uses_its_own_values() -> None:
    code = _code("typescript")
    assert 'import OpenAI from "openai";' in code and "process.env.OPENROUTER_API_KEY" in code
    assert "allow_fallbacks: false" in code and "False" not in code


def _models(verdict: str, broken: list[str]) -> list[dict]:
    return [{"name": "Yours", "current": True},
            {"name": "Open", "current": False, "verdict": verdict, "broken": broken}]


def test_a_match_gives_one_step_the_call_to_try() -> None:
    models = _models("replace", [])
    step = _next(models[1], models, 10)
    assert step["action"] == "copy" and step["title"] == "Try this call on Open"
    assert "10 tests" in step["text"] and step["read"] == []
    assert "rule one out" not in _next(models[1], models, 40)["text"]


def test_a_match_with_new_mistakes_names_them_to_read_first() -> None:
    models = _models("close", ["a", "b"])
    step = _next(models[1], models, 10)
    assert step["action"] == "copy" and step["read"] == ["a", "b"]


def test_without_a_match_the_one_step_is_not_a_call() -> None:
    models = _models("not_yet", ["a"])
    assert _next(models[1], models, 10)["action"] == "grid"
    assert _next(None, models, 10)["action"] == "grid"
    assert _next(None, models[:1], 10)["action"] == "models"  # only the current model ran


def test_drafted_tests_are_asked_for_one_of_the_four_kinds() -> None:
    for kind in ("common-path", "edge-case", "ambiguous", "adversarial"):
        assert kind in ws.DRAFT_SYSTEM
