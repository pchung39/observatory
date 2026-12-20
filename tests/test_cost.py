import pytest

from observatory.cost import cost_usd
from observatory.trial import Price

OPUS = Price(input_per_mtok=4, output_per_mtok=20, cache_read_per_mtok=0.2,
             cache_write_per_mtok=5)


def test_openai_style_usage() -> None:
    usage = {"prompt_tokens": 1_000_000, "completion_tokens": 500_000}
    assert cost_usd(usage, Price(input_per_mtok=1, output_per_mtok=2)) == pytest.approx(2.0)


def test_anthropic_usage_prices_cache_separately() -> None:
    usage = {"input_tokens": 100, "cache_read_input_tokens": 1000,
             "cache_creation_input_tokens": 10, "output_tokens": 50,
             "prompt_tokens": 1110, "completion_tokens": 50}
    expected = (100 * 4 + 1000 * 0.2 + 10 * 5 + 50 * 20) / 1_000_000
    assert cost_usd(usage, OPUS) == pytest.approx(expected)


def test_missing_cache_rates_fall_back_to_input_price() -> None:
    usage = {"input_tokens": 0, "cache_read_input_tokens": 1_000_000, "output_tokens": 0}
    assert cost_usd(usage, Price(input_per_mtok=4, output_per_mtok=20)) == pytest.approx(4.0)


def test_openai_cached_tokens_priced_as_cache_reads() -> None:
    usage = {"prompt_tokens": 1000, "completion_tokens": 0,
             "prompt_tokens_details": {"cached_tokens": 800}}
    price = Price(input_per_mtok=1, output_per_mtok=1, cache_read_per_mtok=0.1)
    assert cost_usd(usage, price) == pytest.approx((200 * 1 + 800 * 0.1) / 1_000_000)


def test_unknown_price_or_usage_is_none_not_zero() -> None:
    assert cost_usd({"prompt_tokens": 5, "completion_tokens": 5}, None) is None
    assert cost_usd(None, OPUS) is None


def test_zero_price_is_zero() -> None:
    usage = {"prompt_tokens": 5, "completion_tokens": 5}
    assert cost_usd(usage, Price(input_per_mtok=0, output_per_mtok=0)) == 0
