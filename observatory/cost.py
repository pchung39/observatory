"""Cost from the provider's reported token usage x the setup's price (SPEC §8).

Unknown price or usage gives None, never 0: "free" and "unknown" must not look alike.
"""

from __future__ import annotations

from typing import Any

from observatory.trial import Price

_PER = 1_000_000


def cost_usd(usage: dict[str, Any] | None, price: Price | None) -> float | None:
    if usage is None or price is None:
        return None
    read_rate = price.cache_read_per_mtok if price.cache_read_per_mtok is not None \
        else price.input_per_mtok
    write_rate = price.cache_write_per_mtok if price.cache_write_per_mtok is not None \
        else price.input_per_mtok
    output = int(usage.get("output_tokens", usage.get("completion_tokens")) or 0)

    if "input_tokens" in usage:  # Anthropic: input_tokens excludes cached tokens
        uncached = int(usage.get("input_tokens") or 0)
        read = int(usage.get("cache_read_input_tokens") or 0)
        write = int(usage.get("cache_creation_input_tokens") or 0)
    else:  # OpenAI: prompt_tokens includes cached tokens
        prompt = int(usage.get("prompt_tokens") or 0)
        read = int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
        uncached, write = prompt - read, 0

    return (uncached * price.input_per_mtok + read * read_rate + write * write_rate
            + output * price.output_per_mtok) / _PER
