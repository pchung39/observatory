"""Cost = provider-reported tokens × listed price. Unknown stays None, never 0."""

from observatory.contracts import Deployment


def trial_cost(d: Deployment, input_tokens: int | None, output_tokens: int | None) -> float | None:
    if d.price is None or input_tokens is None or output_tokens is None:
        return None
    return (input_tokens * d.price.input_per_mtok + output_tokens * d.price.output_per_mtok) / 1e6
