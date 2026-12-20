from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from observatory.contracts.catalog import (
    Catalog,
    CatalogModel,
    Endpoint,
    LicenseRule,
    LicensesFile,
    OverridesFile,
    Patch,
    Source,
)

AT = datetime(2026, 12, 20, tzinfo=UTC)
FETCHED = {"kind": "fetched", "url": "https://openrouter.ai/api/v1/models", "at": AT}


def model(**extra: object) -> dict:
    return {"id": "mistralai/mistral-small-3.2", "name": "Mistral Small 3.2", "family": "mistral",
            "sources": [FETCHED], **extra}


def endpoint(**extra: object) -> dict:
    return {"model_id": "mistralai/mistral-small-3.2", "provider": "DeepInfra",
            "tag": "deepinfra/fp8", "precision": "fp8", "input_per_mtok": 0.075,
            "output_per_mtok": 0.2, "source": FETCHED, **extra}


def test_each_source_kind_needs_its_evidence() -> None:
    Source.model_validate(FETCHED)
    Source.model_validate({"kind": "verified", "by": "paul", "at": AT})
    Source.model_validate({"kind": "measured", "run_id": "r-1", "at": AT})
    with pytest.raises(ValidationError, match="url"):
        Source.model_validate({"kind": "fetched", "at": AT})
    with pytest.raises(ValidationError, match="who"):
        Source.model_validate({"kind": "verified", "at": AT})
    with pytest.raises(ValidationError, match="run"):
        Source.model_validate({"kind": "measured", "at": AT})


def test_a_model_needs_at_least_one_source() -> None:
    with pytest.raises(ValidationError, match="source"):
        CatalogModel.model_validate(model(sources=[]))


def test_endpoint_key_identifies_model_variant_and_host() -> None:
    e = Endpoint.model_validate(endpoint(variant="batch"))
    assert e.key == ("mistralai/mistral-small-3.2", "batch", "deepinfra/fp8")


def test_catalog_rejects_endpoints_for_unknown_models_and_duplicates() -> None:
    base = {"version": 1, "fetched_at": AT, "models": [model()]}
    Catalog.model_validate({**base, "endpoints": [endpoint()]})
    with pytest.raises(ValidationError, match="unknown model"):
        Catalog.model_validate({**base, "endpoints": [endpoint(model_id="x/y")]})
    with pytest.raises(ValidationError, match="duplicate endpoint"):
        Catalog.model_validate({**base, "endpoints": [endpoint(), endpoint()]})
    with pytest.raises(ValidationError, match="duplicate model"):
        Catalog.model_validate({**base, "models": [model(), model()], "endpoints": []})


def test_scores_say_whether_they_are_independent() -> None:
    m = CatalogModel.model_validate(model(scores=[{
        "name": "artificial_analysis.intelligence_index", "value": 37, "tier": "independent",
        "source": FETCHED}]))
    assert m.scores[0].tier == "independent"
    with pytest.raises(ValidationError):
        CatalogModel.model_validate(model(scores=[{
            "name": "x", "value": 1, "tier": "vibes", "source": FETCHED}]))


def test_patches_cannot_be_fetched_facts() -> None:
    target = {"model": "mistralai/mistral-small-3.2"}
    Patch.model_validate({"target": target, "field": "license", "value": "apache-2.0",
                          "source": {"kind": "verified", "by": "paul", "at": AT}})
    with pytest.raises(ValidationError, match="verified or measured"):
        Patch.model_validate({"target": target, "field": "license", "value": "apache-2.0",
                              "source": FETCHED})


def test_patch_targets_name_a_model_or_an_endpoint() -> None:
    src = {"kind": "verified", "by": "paul", "at": AT}
    p = Patch.model_validate({"target": {"model": "m/x", "tag": "deepinfra/fp8"},
                              "field": "region", "value": "eu", "source": src})
    assert p.target.tag == "deepinfra/fp8"
    with pytest.raises(ValidationError):
        Patch.model_validate({"target": {}, "field": "region", "value": "eu", "source": src})
    OverridesFile.model_validate({"version": 1, "patches": [p.model_dump()]})


def test_license_rules_classify_commercial_use() -> None:
    rule = LicenseRule.model_validate({"id": "apache-2.0", "commercial": "allowed",
                                       "url": "https://spdx.org/licenses/Apache-2.0.html"})
    assert rule.commercial == "allowed"
    with pytest.raises(ValidationError, match="duplicate license"):
        LicensesFile.model_validate({"version": 1, "licenses": [rule.model_dump()] * 2})
