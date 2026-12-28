import json
from datetime import UTC, date, datetime
from pathlib import Path

from observatory.catalog.sources import (
    MODELS_URL,
    endpoints_url,
    hugging_face_url,
    parse_endpoints,
    parse_models,
    with_hugging_face,
)

FIX = Path(__file__).parent / "fixtures" / "catalog"
AT = datetime(2026, 12, 20, tzinfo=UTC)


def load(name: str) -> dict:
    return json.loads((FIX / name).read_text())


def test_only_open_weight_models_are_kept_and_variants_grouped() -> None:
    models = parse_models(load("or_models.json"), at=AT)
    assert [m.model.id for m in models] == ["acme/swift-8b", "bolt/thinker-70b"]
    swift = models[0]
    assert swift.variants == [None, "batch"]
    assert swift.model.hugging_face_id == "acme/Swift-8B-Instruct"
    assert swift.model.sources[0].url == MODELS_URL


def test_model_facts_are_parsed_and_missing_ones_stay_unknown() -> None:
    swift, thinker = (m.model for m in parse_models(load("or_models.json"), at=AT))
    assert swift.context == 131072 and swift.reasoning == "none"
    assert swift.knowledge_cutoff == date(2025, 6, 30)
    assert swift.released == date(2025, 11, 13)
    assert swift.family == "acme" and swift.license is None and swift.params_b is None
    assert thinker.reasoning == "mandatory" and thinker.expires == date(2027, 1, 31)
    assert thinker.input_modalities == ["text", "image"]


def test_independent_scores_are_kept_with_their_name() -> None:
    swift, thinker = (m.model for m in parse_models(load("or_models.json"), at=AT))
    assert [(s.name, s.value, s.tier) for s in swift.scores] == [
        ("artificial_analysis.intelligence_index", 21.0, "independent")]
    assert thinker.scores == []  # a null score is not a zero


def test_endpoints_parse_prices_features_and_health() -> None:
    eps = parse_endpoints(load("or_endpoints_swift.json"), model_id="acme/swift-8b", variant=None,
                          at=AT)
    fast, precise, flex = eps
    assert (fast.provider, fast.tag, fast.precision) == ("FastHost", "fasthost/fp8", "fp8")
    assert (fast.input_per_mtok, fast.output_per_mtok) == (0.02, 0.05)
    assert fast.structured_outputs and fast.response_format and not fast.tools
    assert fast.status_ok and fast.uptime_1d == 99.7 and fast.latency_ms == 310
    assert fast.throughput_tps == 140.5  # the median: half of requests did better
    assert precise.tools and not precise.structured_outputs
    assert precise.status_ok is False and precise.latency_ms is None
    assert flex.service_tier == "flex"
    assert fast.source.url == endpoints_url("acme/swift-8b")


def test_variant_endpoints_use_the_variant_route() -> None:
    assert endpoints_url("acme/swift-8b", "batch").endswith("/acme/swift-8b:batch/endpoints")


def test_hugging_face_adds_license_size_base_model_and_card_scores() -> None:
    swift = parse_models(load("or_models.json"), at=AT)[0].model
    m = with_hugging_face(swift, load("hf_swift.json"), at=AT)
    assert m.license == "apache-2.0" and m.base_model == "acme/Swift-8B-Base"
    assert m.params_b == 8.03 and m.gated is False
    card = [s for s in m.scores if s.tier == "self_reported"]
    assert [(s.name, s.value) for s in card] == [("model_card.IFEval.inst_level_strict_acc", 81.2)]
    assert m.sources[-1].url == hugging_face_url("acme/Swift-8B-Instruct")


def test_hugging_face_other_licence_uses_its_name_and_gating_counts() -> None:
    thinker = parse_models(load("or_models.json"), at=AT)[1].model
    m = with_hugging_face(thinker, load("hf_thinker.json"), at=AT)
    assert m.license == "bolt-community" and m.gated is True
    assert m.base_model == "bolt/Thinker-70B-Base" and m.params_b is None
