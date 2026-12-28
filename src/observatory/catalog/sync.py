"""Fetch the catalog from public sources, compare it with the last snapshot, write it.

Requests are sequential and identify as observatory-catalog-sync. A failed request for one
model becomes a warning; that model then has unknown facts. Only the model list is required.
"""

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from observatory.catalog.sources import (
    MODELS_URL,
    endpoints_url,
    hugging_face_url,
    parse_endpoints,
    parse_models,
    with_hugging_face,
)
from observatory.contracts.catalog import Catalog, CatalogModel, Endpoint

USER_AGENT = "observatory-catalog-sync"
OPENROUTER_HOST = httpx.URL(MODELS_URL).host
RETRYABLE = {429, 500, 502, 503, 504}
BACKOFF_S = (1.0, 4.0)
# Health numbers change on every sync; a diff of them is noise.
VOLATILE = {"uptime_1d", "latency_ms", "throughput_tps", "status_ok", "source", "sources",
            "scores"}


def catalog_client() -> httpx.Client:
    return httpx.Client(headers={"user-agent": USER_AGENT}, timeout=30.0, follow_redirects=True)


@dataclass
class SyncResult:
    catalog: Catalog
    warnings: list[str] = field(default_factory=list)


def _get(client: httpx.Client, url: str, sleep: Callable[[float], None],
         key: str | None = None) -> Any:
    """GET JSON, retrying transient failures. Raises httpx.HTTPStatusError when it gives up.
    The key is OpenRouter's, so no other site is ever sent it."""
    headers = {"user-agent": USER_AGENT}
    if key and httpx.URL(url).host == OPENROUTER_HOST:
        headers["authorization"] = f"Bearer {key}"
    for attempt in range(len(BACKOFF_S) + 1):
        try:
            r = client.get(url, headers=headers)
        except httpx.TransportError:
            if attempt == len(BACKOFF_S):
                raise
            sleep(BACKOFF_S[attempt])
            continue
        if r.status_code in RETRYABLE and attempt < len(BACKOFF_S):
            sleep(BACKOFF_S[attempt])
            continue
        r.raise_for_status()
        return r.json()
    raise AssertionError("unreachable")


def _why(e: Exception) -> str:
    if isinstance(e, httpx.HTTPStatusError):
        return f"HTTP {e.response.status_code}"
    return type(e).__name__


def sync(client: httpx.Client, *, at: datetime,
         sleep: Callable[[float], None] = time.sleep, key: str | None = None) -> SyncResult:
    """With an OpenRouter key, each host also comes with its speed over the last 30 minutes."""
    warnings: list[str] = []
    try:
        try:
            listing = _get(client, MODELS_URL, sleep, key)
        except httpx.HTTPStatusError as e:
            if not key or e.response.status_code not in (401, 403):
                raise
            warnings.append("OpenRouter didn't accept your key, so host speeds are unknown")
            key = None  # the list itself is public
            listing = _get(client, MODELS_URL, sleep)
    except (httpx.HTTPError, ValueError) as e:
        raise RuntimeError(f"could not fetch the model list: {_why(e)}") from e
    models: list[CatalogModel] = []
    endpoints: list[Endpoint] = []
    for parsed in parse_models(listing, at=at):
        model = parsed.model
        if model.hugging_face_id:
            try:
                hf = _get(client, hugging_face_url(model.hugging_face_id), sleep)
                model = with_hugging_face(model, hf, at=at)
            except (httpx.HTTPError, ValueError) as e:
                warnings.append(f"Hugging Face facts for {model.hugging_face_id}: {_why(e)}; "
                                "license and size unknown")
        models.append(model)
        for variant in parsed.variants:
            try:
                data = _get(client, endpoints_url(model.id, variant), sleep, key)
                endpoints += parse_endpoints(data, model_id=model.id, variant=variant, at=at)
            except (httpx.HTTPError, ValueError) as e:
                route = model.id + (f":{variant}" if variant else "")
                warnings.append(f"endpoints for {route}: {_why(e)}; not selectable")
    return SyncResult(Catalog(version=1, fetched_at=at, models=models, endpoints=endpoints),
                      warnings)


@dataclass
class Diff:
    added_models: list[str] = field(default_factory=list)
    removed_models: list[str] = field(default_factory=list)
    added_endpoints: list[str] = field(default_factory=list)
    removed_endpoints: list[str] = field(default_factory=list)
    changes: list[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.added_models or self.removed_models or self.added_endpoints
                    or self.removed_endpoints or self.changes)

    def summary(self) -> str:
        parts = [f"{len(self.added_models)} models added",
                 f"{len(self.removed_models)} removed",
                 f"{len(self.added_endpoints)} endpoints added",
                 f"{len(self.removed_endpoints)} removed",
                 f"{len(self.changes)} facts changed"]
        return " · ".join(parts)


def _label(e: Endpoint) -> str:
    return f"{e.model_id}{':' + e.variant if e.variant else ''} @ {e.tag}"


def _changed(label: str, old: dict, new: dict) -> list[str]:
    return [f"{label}: {k}: {old.get(k)} → {new.get(k)}" for k in sorted(set(old) | set(new))
            if k not in VOLATILE and old.get(k) != new.get(k)]


def diff(old: Catalog | None, new: Catalog) -> Diff:
    d = Diff()
    old_m = {m.id: m for m in old.models} if old else {}
    new_m = {m.id: m for m in new.models}
    d.added_models = sorted(set(new_m) - set(old_m))
    d.removed_models = sorted(set(old_m) - set(new_m))
    for mid in sorted(set(old_m) & set(new_m)):
        d.changes += _changed(mid, old_m[mid].model_dump(mode="json"),
                              new_m[mid].model_dump(mode="json"))
    old_e = {e.key: e for e in old.endpoints} if old else {}
    new_e = {e.key: e for e in new.endpoints}
    d.added_endpoints = sorted(_label(new_e[k]) for k in set(new_e) - set(old_e))
    d.removed_endpoints = sorted(_label(old_e[k]) for k in set(old_e) - set(new_e))
    for k in sorted(set(old_e) & set(new_e), key=str):
        d.changes += _changed(_label(new_e[k]), old_e[k].model_dump(mode="json"),
                              new_e[k].model_dump(mode="json"))
    return d


def write_snapshot(catalog: Catalog, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = catalog.model_dump(mode="json", exclude_defaults=False)
    path.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")


def load_snapshot(path: Path) -> Catalog | None:
    if not path.exists():
        return None
    return Catalog.model_validate_json(path.read_text())
