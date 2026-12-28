import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from observatory.catalog.sync import diff, load_snapshot, sync, write_snapshot

FIX = Path(__file__).parent / "fixtures" / "catalog"
AT = datetime(2026, 12, 20, tzinfo=UTC)


def routes(overrides: dict[str, httpx.Response] | None = None):
    files = {
        "/api/v1/models": "or_models.json",
        "/api/v1/models/acme/swift-8b/endpoints": "or_endpoints_swift.json",
        "/api/models/acme/Swift-8B-Instruct": "hf_swift.json",
        "/api/models/bolt/Thinker-70B": "hf_thinker.json",
    }
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        seen.append(path)
        assert "observatory" in request.headers["user-agent"]
        if overrides and path in overrides:
            return overrides[path]
        if path in files:
            return httpx.Response(200, json=json.loads((FIX / files[path]).read_text()))
        if path.endswith("/endpoints"):
            return httpx.Response(200, json={"data": {"endpoints": []}})
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handler)), seen


def test_sync_builds_a_catalog_from_all_three_sources() -> None:
    client, seen = routes()
    result = sync(client, at=AT, sleep=lambda s: None)
    cat = result.catalog
    assert [m.id for m in cat.models] == ["acme/swift-8b", "bolt/thinker-70b"]
    swift = cat.models[0]
    assert swift.license == "apache-2.0" and swift.params_b == 8.03
    assert len([e for e in cat.endpoints if e.model_id == "acme/swift-8b"]) == 3
    assert "/api/v1/models/acme/swift-8b:batch/endpoints" in seen
    assert result.warnings == []


def test_failed_fetches_become_warnings_not_crashes() -> None:
    client, _ = routes({"/api/models/bolt/Thinker-70B": httpx.Response(500),
                        "/api/v1/models/bolt/thinker-70b/endpoints": httpx.Response(503)})
    result = sync(client, at=AT, sleep=lambda s: None)
    assert any("bolt/Thinker-70B" in w and "500" in w for w in result.warnings)
    assert any("bolt/thinker-70b" in w and "503" in w for w in result.warnings)
    thinker = next(m for m in result.catalog.models if m.id == "bolt/thinker-70b")
    assert thinker.license is None  # unknown, not guessed


def test_transient_errors_are_retried() -> None:
    calls = {"n": 0}
    data = json.loads((FIX / "or_models.json").read_text())

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/models":
            calls["n"] += 1
            return httpx.Response(429) if calls["n"] == 1 else httpx.Response(200, json=data)
        return httpx.Response(200, json={"data": {"endpoints": []}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert sync(client, at=AT, sleep=lambda s: None).catalog.models
    assert calls["n"] == 2


def test_the_model_list_failing_is_an_error() -> None:
    client, _ = routes({"/api/v1/models": httpx.Response(500)})
    with pytest.raises(RuntimeError, match="model list"):
        sync(client, at=AT, sleep=lambda s: None)


def _catalog():
    client, _ = routes()
    return sync(client, at=AT, sleep=lambda s: None).catalog


def test_diff_names_added_removed_and_changed_facts() -> None:
    old = _catalog()
    swift_eps = [e for e in old.endpoints if e.tag == "fasthost/fp8"]
    new_eps = [e.model_copy(update={"output_per_mtok": 0.08, "uptime_1d": 50.0})
               if e.tag == "fasthost/fp8" and e.variant is None else e for e in old.endpoints]
    new = old.model_copy(update={
        "models": [old.models[0]], "endpoints": [e for e in new_eps
                                                 if e.model_id == "acme/swift-8b"]})
    d = diff(old, new)
    assert d.removed_models == ["bolt/thinker-70b"] and d.added_models == []
    assert any("fasthost/fp8" in c and "output_per_mtok: 0.05 → 0.08" in c for c in d.changes)
    assert not any("uptime" in c for c in d.changes)  # health numbers change every sync
    assert swift_eps


def test_diff_against_nothing_adds_everything() -> None:
    d = diff(None, _catalog())
    assert d.added_models == ["acme/swift-8b", "bolt/thinker-70b"] and not d.empty


def test_snapshot_round_trips(tmp_path: Path) -> None:
    cat = _catalog()
    path = tmp_path / "snapshot.json"
    write_snapshot(cat, path)
    assert load_snapshot(path) == cat
    assert load_snapshot(tmp_path / "missing.json") is None


def test_renamed_hugging_face_repos_are_followed() -> None:
    from observatory.catalog.sync import catalog_client
    assert catalog_client().follow_redirects is True


def test_the_key_goes_to_openrouter_and_nowhere_else() -> None:
    """Speeds are only shown to signed-in requests. The same sync also asks Hugging Face."""
    seen: dict[str, set] = {}
    data = json.loads((FIX / "or_models.json").read_text())

    def handler(request: httpx.Request) -> httpx.Response:
        seen.setdefault(request.url.host, set()).add(request.headers.get("authorization"))
        return httpx.Response(200, json=data if request.url.path == "/api/v1/models"
                              else {"data": {"endpoints": []}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    sync(client, at=AT, sleep=lambda s: None, key="made-up")
    assert seen.pop("openrouter.ai") == {"Bearer made-up"}
    assert seen and all(v == {None} for v in seen.values())
    sync(client, at=AT, sleep=lambda s: None)
    assert seen["openrouter.ai"] == {None}


def test_a_refused_key_still_gives_a_list() -> None:
    data = json.loads((FIX / "or_models.json").read_text())

    def handler(request: httpx.Request) -> httpx.Response:
        if "authorization" in request.headers:
            return httpx.Response(401)
        return httpx.Response(200, json=data if request.url.path == "/api/v1/models"
                              else {"data": {"endpoints": []}})

    result = sync(httpx.Client(transport=httpx.MockTransport(handler)), at=AT,
                  sleep=lambda s: None, key="made-up")
    assert result.catalog.models and "didn't accept your key" in result.warnings[0]
