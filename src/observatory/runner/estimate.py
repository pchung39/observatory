"""What a call could cost before it is sent.

The ceiling is what the budget reserves. Byte-level tokenizers never produce more
tokens than the text has bytes, so the input bound is the byte length of the whole
JSON request body: its keys and punctuation outnumber the few special tokens a chat
template adds. Output is capped by max_tokens. For providers whose tokenizer is not
public this is very likely but not provable, so live runs compare every ceiling
with the reported usage.

The typical estimate (about 4 characters per input token, half the output cap) is
for display only and never used to reserve budget.
"""

import json
from dataclasses import dataclass

from observatory.contracts import Deployment

from .events import ChatRequest

CHARS_PER_TOKEN = 4
TYPICAL_OUTPUT_SHARE = 0.5


@dataclass(frozen=True)
class Estimate:
    input_tokens_ceiling: int
    output_tokens_cap: int
    ceiling_usd: float | None  # None when the deployment is unpriced
    typical_usd: float | None
    priced: bool


def estimate(request: ChatRequest, d: Deployment) -> Estimate:
    body = {"model": request.model, "messages": request.messages,
            "max_tokens": request.max_tokens, **request.extra,
            **({"tools": request.tools} if request.tools else {})}
    in_ceiling = len(json.dumps(body, ensure_ascii=False).encode())
    out_cap = request.max_tokens
    if d.provider == "offline":
        return Estimate(in_ceiling, out_cap, 0.0, 0.0, True)
    if d.price is None:
        return Estimate(in_ceiling, out_cap, None, None, False)
    p = d.price
    chars = sum(len(m["content"]) for m in request.messages if isinstance(m.get("content"), str))
    chars += len(json.dumps(request.tools, ensure_ascii=False)) if request.tools else 0
    ceiling = (in_ceiling * p.input_per_mtok + out_cap * p.output_per_mtok) / 1e6
    typical = (chars / CHARS_PER_TOKEN * p.input_per_mtok
               + out_cap * TYPICAL_OUTPUT_SHARE * p.output_per_mtok) / 1e6
    return Estimate(in_ceiling, out_cap, ceiling, typical, True)
