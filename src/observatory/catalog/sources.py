"""Parse public API responses into catalog records. Pure functions: no network here.

Nothing is invented: a field the source does not give stays None (unknown), and a null
score is dropped rather than read as zero.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from observatory.contracts.catalog import CatalogModel, Endpoint, Reasoning, Score, Source

OPENROUTER = "https://openrouter.ai/api/v1"
MODELS_URL = f"{OPENROUTER}/models"
HUGGING_FACE = "https://huggingface.co/api/models"


def endpoints_url(model_id: str, variant: str | None = None) -> str:
    return f"{OPENROUTER}/models/{model_id}{':' + variant if variant else ''}/endpoints"


def hugging_face_url(hf_id: str) -> str:
    return f"{HUGGING_FACE}/{hf_id}"


def _fetched(url: str, at: datetime) -> Source:
    return Source(kind="fetched", url=url, at=at)


def _per_mtok(per_token: Any) -> float | None:
    try:
        return round(float(per_token) * 1_000_000, 6)
    except (TypeError, ValueError):
        return None


def _date(value: Any) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _reasoning(value: Any) -> Reasoning:
    if not value:
        return "none"
    return "mandatory" if value.get("mandatory") else "optional"


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


def _median(value: Any) -> float | None:
    """OpenRouter gives speeds as percentiles, and only to signed-in requests."""
    return _number(value.get("p50")) if isinstance(value, dict) else _number(value)


@dataclass(frozen=True)
class ParsedModel:
    model: CatalogModel
    variants: list[str | None]  # None is the standard route


def parse_models(payload: dict, *, at: datetime) -> list[ParsedModel]:
    """Open-weight models from OpenRouter's model list, with variants grouped."""
    groups: dict[str, list[dict]] = {}
    for m in payload.get("data", []):
        if not m.get("is_open_weight"):
            continue
        base = m["id"].split(":", 1)[0]
        groups.setdefault(base, []).append(m)
    out = []
    for base, records in groups.items():
        records.sort(key=lambda r: (":" in r["id"], r["id"]))
        main = records[0]  # the standard route when there is one
        variants = [r["id"].split(":", 1)[1] if ":" in r["id"] else None for r in records]
        aa = ((main.get("benchmarks") or {}).get("artificial_analysis") or {})
        scores = [Score(name=f"artificial_analysis.{k}", value=float(v), tier="independent",
                        source=_fetched(MODELS_URL, at))
                  for k, v in sorted(aa.items()) if _number(v) is not None]
        created = main.get("created")
        model = CatalogModel(
            id=base,
            name=main.get("name", base).split(": ", 1)[-1],
            family=base.split("/", 1)[0],
            hugging_face_id=main.get("hugging_face_id"),
            context=main.get("context_length"),
            input_modalities=list((main.get("architecture") or {}).get("input_modalities") or []),
            reasoning=_reasoning(main.get("reasoning")),
            knowledge_cutoff=_date(main.get("knowledge_cutoff")),
            released=datetime.fromtimestamp(created, UTC).date() if created else None,
            expires=_date(main.get("expiration_date")),
            scores=scores,
            sources=[_fetched(MODELS_URL, at)],
        )
        out.append(ParsedModel(model, variants))
    return out


def parse_endpoints(payload: dict, *, model_id: str, variant: str | None,
                    at: datetime) -> list[Endpoint]:
    """The hosts serving one model route, from OpenRouter's endpoints list."""
    url = endpoints_url(model_id, variant)
    out = []
    for e in (payload.get("data") or {}).get("endpoints", []):
        params = set(e.get("supported_parameters") or [])
        pricing = e.get("pricing") or {}
        status = e.get("status")
        out.append(Endpoint(
            model_id=model_id, variant=variant,
            provider=e.get("provider_name", "unknown"),
            tag=e.get("tag") or e.get("provider_name", "unknown").lower(),
            precision=e.get("quantization") or None,
            service_tier=e.get("service_tier") or None,
            input_per_mtok=_per_mtok(pricing.get("prompt")),
            output_per_mtok=_per_mtok(pricing.get("completion")),
            context=e.get("context_length"),
            max_output=e.get("max_completion_tokens"),
            structured_outputs="structured_outputs" in params,
            response_format="response_format" in params,
            tools="tools" in params, one_call="parallel_tool_calls" in params,
            status_ok=None if status is None else status == 0,
            uptime_1d=_number(e.get("uptime_last_1d")),
            latency_ms=_median(e.get("latency_last_30m")),
            throughput_tps=_median(e.get("throughput_last_30m")),
            source=_fetched(url, at),
        ))
    return out


def _card_scores(payload: dict, source: Source) -> list[Score]:
    scores = []
    for entry in payload.get("model-index") or []:
        for result in entry.get("results") or []:
            dataset = (result.get("dataset") or {}).get("name") or "unknown"
            for metric in result.get("metrics") or []:
                value = _number(metric.get("value"))
                if value is not None:
                    scores.append(Score(
                        name=f"model_card.{dataset}.{metric.get('type') or 'value'}",
                        value=value, tier="self_reported", source=source))
    return scores


def with_hugging_face(model: CatalogModel, payload: dict, *, at: datetime) -> CatalogModel:
    """Add license, size, base model, gating and model-card scores from Hugging Face."""
    source = _fetched(hugging_face_url(payload.get("id") or model.hugging_face_id or ""), at)
    card = payload.get("cardData") or {}
    license_ = card.get("license")
    if license_ == "other":
        license_ = card.get("license_name") or "other"
    if not license_:
        tag = next((t for t in payload.get("tags") or [] if t.startswith("license:")), None)
        license_ = tag.split(":", 1)[1] if tag else None
    base = card.get("base_model")
    if isinstance(base, list):
        base = base[0] if base else None
    total = (payload.get("safetensors") or {}).get("total")
    gated = payload.get("gated")
    return model.model_copy(update={
        "license": license_,
        "base_model": base,
        "params_b": round(total / 1e9, 2) if _number(total) else None,
        "gated": None if gated is None else bool(gated),
        "scores": [*model.scores, *_card_scores(payload, source)],
        "sources": [*model.sources, source],
    })
