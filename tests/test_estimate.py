import json

import pytest

from observatory.contracts import Deployment, Price
from observatory.runner.cost import trial_cost
from observatory.runner.estimate import estimate
from observatory.runner.events import ChatRequest

PRICE = Price(input_per_mtok=2.0, output_per_mtok=8.0, source="x", as_of="2026-12-20")
REQ = ChatRequest(model="m", messages=[{"role": "system", "content": "Answer in JSON."},
                                       {"role": "user", "content": "héllo " * 100}],
                  max_tokens=200)


def dep(provider: str = "openai_compat", price: Price | None = PRICE) -> Deployment:
    extra = {"script": "s"} if provider == "offline" else {"base_url": "https://x.test"}
    return Deployment(id="d", role="candidate", provider=provider, model="m", price=price,
                      **extra)


def body_bytes(r: ChatRequest) -> int:
    body = {"model": r.model, "messages": r.messages, "max_tokens": r.max_tokens, **r.extra}
    return len(json.dumps(body, ensure_ascii=False).encode())


def test_ceiling_counts_every_byte_of_the_body_and_the_full_output_cap() -> None:
    e = estimate(REQ, dep())
    assert e.input_tokens_ceiling == body_bytes(REQ)
    assert e.output_tokens_cap == 200
    assert e.ceiling_usd == pytest.approx((body_bytes(REQ) * 2.0 + 200 * 8.0) / 1e6)


def test_ceiling_covers_any_usage_within_the_bounds() -> None:
    e = estimate(REQ, dep())
    worst = trial_cost(dep(), e.input_tokens_ceiling, e.output_tokens_cap)
    assert e.ceiling_usd >= worst
    assert e.ceiling_usd >= trial_cost(dep(), 120, 30)


def test_typical_is_labelled_and_below_the_ceiling() -> None:
    e = estimate(REQ, dep())
    chars = sum(len(m["content"]) for m in REQ.messages)
    assert e.typical_usd == pytest.approx((chars / 4 * 2.0 + 100 * 8.0) / 1e6)
    assert e.typical_usd < e.ceiling_usd


def test_unpriced_real_deployment_has_no_ceiling() -> None:
    e = estimate(REQ, dep(price=None))
    assert e.ceiling_usd is None and e.typical_usd is None and not e.priced


def test_offline_costs_nothing() -> None:
    e = estimate(REQ, dep("offline", price=None))
    assert e.ceiling_usd == 0 and e.typical_usd == 0 and e.priced
