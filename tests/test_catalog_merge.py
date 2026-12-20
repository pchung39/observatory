from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from observatory.catalog.merge import (
    MergeError,
    load_licenses,
    load_patches,
    resolve,
    staleness,
)
from observatory.contracts.catalog import Catalog, Patch

AT = datetime(2026, 12, 20, tzinfo=UTC)
FETCHED = {"kind": "fetched", "url": "https://openrouter.ai/api/v1/models", "at": AT}


def catalog() -> Catalog:
    return Catalog.model_validate({
        "version": 1, "fetched_at": AT,
        "models": [{"id": "acme/swift-8b", "name": "Swift 8B", "family": "acme",
                    "license": "apache-2.0", "sources": [FETCHED]}],
        "endpoints": [
            {"model_id": "acme/swift-8b", "provider": "FastHost", "tag": "fasthost/fp8",
             "precision": "fp8", "source": FETCHED},
            {"model_id": "acme/swift-8b", "variant": "batch", "provider": "FastHost",
             "tag": "fasthost/fp8", "precision": "fp8", "source": FETCHED}]})


def patch(field: str, value: object, kind: str = "verified", tag: str | None = None,
          at: datetime = AT, variant: str | None = None) -> Patch:
    src = {"kind": kind, "at": at, **({"by": "paul"} if kind == "verified" else {"run_id": "p-1"})}
    return Patch.model_validate({"target": {"model": "acme/swift-8b", "tag": tag,
                                            "variant": variant},
                                 "field": field, "value": value, "source": src})


def test_without_patches_facts_keep_their_fetched_source() -> None:
    r = resolve(catalog(), [])
    assert r.model("acme/swift-8b").license == "apache-2.0"
    assert r.source_of("acme/swift-8b", None, None, "license").kind == "fetched"


def test_a_verified_patch_overrides_a_fetched_fact() -> None:
    r = resolve(catalog(), [patch("license", "llama3.3")])
    assert r.model("acme/swift-8b").license == "llama3.3"
    assert r.source_of("acme/swift-8b", None, None, "license").kind == "verified"


def test_measured_beats_verified_whatever_the_order() -> None:
    later_verified = patch("precision", "bf16", tag="fasthost/fp8", at=AT + timedelta(days=1))
    measured = patch("precision", "fp4", kind="measured", tag="fasthost/fp8")
    for patches in ([later_verified, measured], [measured, later_verified]):
        r = resolve(catalog(), patches)
        e = r.endpoint("acme/swift-8b", None, "fasthost/fp8")
        assert e.precision == "fp4"
        assert r.source_of("acme/swift-8b", None, "fasthost/fp8", "precision").kind == "measured"


def test_same_kind_latest_wins() -> None:
    old = patch("region", "us", tag="fasthost/fp8")
    new = patch("region", "eu", tag="fasthost/fp8", at=AT + timedelta(days=2))
    assert resolve(catalog(), [new, old]).endpoint("acme/swift-8b", None,
                                                   "fasthost/fp8").region == "eu"


def test_an_endpoint_patch_without_variant_applies_to_every_variant() -> None:
    r = resolve(catalog(), [patch("region", "eu", tag="fasthost/fp8")])
    assert r.endpoint("acme/swift-8b", "batch", "fasthost/fp8").region == "eu"
    r = resolve(catalog(), [patch("region", "eu", tag="fasthost/fp8", variant="batch")])
    assert r.endpoint("acme/swift-8b", None, "fasthost/fp8").region is None


def test_patches_must_name_a_real_target_and_field() -> None:
    with pytest.raises(MergeError, match="no model"):
        resolve(catalog(), [Patch.model_validate({**patch("license", "x").model_dump(),
                                                  "target": {"model": "nope/x"}})])
    with pytest.raises(MergeError, match="no field 'colour'"):
        resolve(catalog(), [patch("colour", "red")])
    with pytest.raises(MergeError, match="no endpoint"):
        resolve(catalog(), [patch("region", "eu", tag="other/bf16")])


def test_patched_values_are_validated() -> None:
    with pytest.raises(MergeError, match="context"):
        resolve(catalog(), [patch("context", "very long", tag="fasthost/fp8")])


def test_bundled_licenses_classify_common_terms() -> None:
    rules = load_licenses()
    assert rules.lookup("apache-2.0").commercial == "allowed"
    assert rules.lookup("MIT").commercial == "allowed"  # case-insensitive
    assert rules.lookup("cc-by-nc-4.0").commercial == "not_allowed"
    assert rules.lookup("llama3.1").commercial == "restricted"
    assert rules.lookup("some-new-license") is None


def test_project_overrides_are_added_to_bundled_ones(tmp_path: Path) -> None:
    (tmp_path / "overrides.yaml").write_text(
        "version: 1\npatches:\n  - target: {model: acme/swift-8b}\n    field: license\n"
        "    value: mit\n    source: {kind: verified, by: paul, at: 2026-12-20T00:00:00Z}\n")
    patches = load_patches(tmp_path)
    assert [p.value for p in patches if p.target.model == "acme/swift-8b"] == ["mit"]


def test_staleness_warns_by_age() -> None:
    assert staleness(catalog(), AT + timedelta(days=3)) == []
    week = staleness(catalog(), AT + timedelta(days=8))
    assert len(week) == 1 and "8 days old" in week[0] and "sync" in week[0]
    month = staleness(catalog(), AT + timedelta(days=31))
    assert any("prices are 31 days old" in w for w in month)
