"""The call to paste into the app: the settings the tests really sent, as code.

It is written from a saved request, so what is pasted is what was measured. The prompt and the
test's input are left out: those are the app's own, and it already has them.
"""

import json
import re

# What the openai library accepts by name. Anything else has to go through extra_body.
NAMED = {"temperature", "top_p", "max_tokens", "max_completion_tokens", "response_format",
         "tools", "tool_choice", "parallel_tool_calls", "seed", "stop", "presence_penalty",
         "frequency_penalty", "logit_bias", "reasoning_effort"}
NOT_SETTINGS = {"model", "messages", "stream", "stream_options"}  # streaming only timed the test
SAID_BY = {"system": "system_prompt", "user": "user_message", "assistant": "answer_start"}
WIDTH = 66  # so a line fits the page without scrolling


def language_of(sources: list[str]) -> str:
    """The language of the file the call was found in."""
    path = sources[0].rsplit(":", 1)[0] if sources else ""
    return "typescript" if re.search(r"\.[cm]?[jt]sx?$", path) else "python"


def _literal(v: object, js: bool, indent: int = 0, used: int = 0) -> str:
    """A value as source code: on one line when it fits, else one entry a line."""
    if v is None or isinstance(v, bool):
        return json.dumps(v) if js else repr(v)
    if not isinstance(v, dict | list) or not v:
        return json.dumps(v, ensure_ascii=False)

    def key(k: str) -> str:
        return k if js and re.fullmatch(r"[A-Za-z_$][\w$]*", k) else json.dumps(k)

    def entries(depth: int) -> list[str]:
        if isinstance(v, dict):
            return [f"{key(str(k))}: {_literal(x, js, depth, len(str(k)) + 4)}"
                    for k, x in v.items()]
        return [_literal(x, js, depth) for x in v]

    opening, closing = "{}" if isinstance(v, dict) else "[]"
    inner = entries(indent + 1)
    line = ", ".join(inner)
    if "\n" not in line and 4 * indent + used + len(line) <= WIDTH:
        return f"{{ {line} }}" if js and opening == "{" else opening + line + closing
    pad = "    " * (indent + 1)
    return (opening + "\n" + "".join(f"{pad}{x},\n" for x in inner) + "    " * indent + closing)


def call_code(language: str, body: dict, *, base_url: str, key_env: str | None,
              roles: list[str]) -> str:
    """The call as Python or TypeScript, using the openai library."""
    settings = {k: v for k, v in body.items() if k not in NOT_SETTINGS}
    has_tools = bool(settings.pop("tools", None))  # the app has these already, so not repeated
    named = {k: v for k, v in settings.items() if k in NAMED}
    extra = {k: v for k, v in settings.items() if k not in NAMED}
    model, url = json.dumps(body["model"]), json.dumps(base_url)
    if language == "typescript":
        said = [f'        {{ role: "{r}", content: {_camel(SAID_BY[r])} }},' for r in roles]
        key = f"process.env.{key_env}" if key_env else '"unused"'
        lines = ['import OpenAI from "openai";', "", "const client = new OpenAI({",
                 f"    baseURL: {url},", f"    apiKey: {key},", "});", "",
                 "const response = await client.chat.completions.create({",
                 f"    model: {model},", "    messages: [  // your prompt, unchanged", *said,
                 "    ],"]
        lines += [f"    {k}: {_literal(v, True, 1, len(k) + 2)}," for k, v in named.items()]
        if extra:  # spread, because the library's types do not know the host's own settings
            lines.append(f"    ...{_literal(extra, True, 1, 3)},")
        return "\n".join([*lines, "});", "const answer = response.choices[0].message.content;"])
    said = [f'        {{"role": "{r}", "content": {SAID_BY[r]}}},' for r in roles]
    key = f'os.environ["{key_env}"]' if key_env else '"unused"'
    lines = [*(["import os", ""] if key_env else []), "from openai import OpenAI", "",
             "client = OpenAI(", f"    base_url={url},", f"    api_key={key},", ")", "",
             "response = client.chat.completions.create(", f"    model={model},",
             "    messages=[  # your prompt, unchanged", *said, "    ],"]
    if has_tools:
        lines.append("    tools=tools,  # yours, in OpenAI's format")
    lines += [f"    {k}={_literal(v, False, 1, len(k) + 1)}," for k, v in named.items()]
    if extra:
        lines.append(f"    extra_body={_literal(extra, False, 1, 11)},")
    end = ["message = response.choices[0].message",
           "# message.tool_calls has the tools to run, message.content the answer"] if has_tools \
        else ["answer = response.choices[0].message.content"]
    return "\n".join([*lines, ")", *end])


def _camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(w.title() for w in rest)
