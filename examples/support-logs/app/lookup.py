"""Find the deployment ID a support engineer is asking about."""

import json
import os
from pathlib import Path

from openai import OpenAI

SYSTEM = (
    'You read deployment logs. Answer with JSON only: {"deployment_id": "<id>"}. '
    "Use the record for the service and environment asked about. If no record matches, "
    'or the question does not say which service, answer {"deployment_id": null}.'
)

client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])


def lookup(question: str, log_path: Path) -> str | None:
    logs = log_path.read_text()
    response = client.chat.completions.create(
        model=os.environ.get("LOOKUP_MODEL", "frontier-model"),
        messages=[
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": f"Logs:\n{logs}\n\nQuestion: {question}"},
        ],
        response_format={"type": "json_object"},
    )
    return json.loads(response.choices[0].message.content)["deployment_id"]
