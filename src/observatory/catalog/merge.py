"""Merge fetched facts with verified and measured patches.

Precedence: measured beats verified beats fetched; within a kind, the latest wins.
The result remembers where each final value came from.
"""

from dataclasses import dataclass
from datetime import datetime
from importlib.resources import files
from pathlib import Path

import yaml
from pydantic import ValidationError

from observatory.contracts.catalog import (
    PRECEDENCE,
    Catalog,
    CatalogModel,
    Endpoint,
    LicensesFile,
    OverridesFile,
    Patch,
    Source,
)

STALE_DAYS = 7  # endpoint facts: status, limits, features
PRICE_STALE_DAYS = 30

DATA = files("observatory.catalog") / "data"


class MergeError(Exception):
    """A patch names something that does not exist, or a value that does not fit."""


def load_licenses() -> LicensesFile:
    return LicensesFile.model_validate(yaml.safe_load((DATA / "licenses.yaml").read_text()))


def load_patches(project_catalog_dir: Path | None = None) -> list[Patch]:
    """Bundled overrides, the project's overrides, and the project's measured facts."""
    texts = [(DATA / "overrides.yaml").read_text()]
    if project_catalog_dir is not None:
        for name in ("overrides.yaml", "measured.yaml"):
            path = project_catalog_dir / name
            if path.exists():
                texts.append(path.read_text())
    patches: list[Patch] = []
    for text in texts:
        patches += OverridesFile.model_validate(yaml.safe_load(text)).patches
    return patches


EndpointKey = tuple[str, str | None, str]


@dataclass(frozen=True)
class Resolved:
    catalog: Catalog
    provenance: dict[tuple[str, str | None, str | None, str], Source]

    def model(self, model_id: str) -> CatalogModel:
        return next(m for m in self.catalog.models if m.id == model_id)

    def endpoint(self, model_id: str, variant: str | None, tag: str) -> Endpoint:
        return next(e for e in self.catalog.endpoints if e.key == (model_id, variant, tag))

    def source_of(self, model_id: str, variant: str | None, tag: str | None,
                  field: str) -> Source:
        """Where a value came from: its patch, else the record's own fetched source."""
        found = self.provenance.get((model_id, variant, tag, field))
        if found is not None:
            return found
        if tag is None:
            return self.model(model_id).sources[0]
        return self.endpoint(model_id, variant, tag).source


def _rank(p: Patch) -> tuple[int, datetime]:
    return (PRECEDENCE[p.source.kind], p.source.at)


def resolve(catalog: Catalog, patches: list[Patch]) -> Resolved:
    models = {m.id: m.model_dump() for m in catalog.models}
    endpoints = {e.key: e.model_dump() for e in catalog.endpoints}
    provenance: dict[tuple[str, str | None, str | None, str], Source] = {}
    # Apply lowest precedence first so the strongest patch is applied last.
    for p in sorted(patches, key=_rank):
        t = p.target
        if t.model not in models and p.source.kind == "measured":
            continue  # measured on a model the catalog no longer lists
        if t.model not in models:
            raise MergeError(f"patch on {p.field}: no model {t.model} in the catalog")
        if t.tag is None:
            targets: list[tuple[dict, tuple]] = [(models[t.model], (t.model, None, None))]
            fields = CatalogModel.model_fields
        else:
            keys = [k for k in endpoints if k[0] == t.model and k[2] == t.tag
                    and (t.variant is None or k[1] == t.variant)]
            if not keys:
                raise MergeError(f"patch on {p.field}: no endpoint {t.tag} for {t.model}")
            targets = [(endpoints[k], (k[0], k[1], k[2])) for k in keys]
            fields = Endpoint.model_fields
        if p.field not in fields or p.field in ("id", "model_id", "tag", "variant", "source",
                                                "sources"):
            raise MergeError(f"patch on {t.model}: no field '{p.field}' can be patched")
        for record, key in targets:
            record[p.field] = p.value
            provenance[(*key, p.field)] = p.source
    try:
        merged = Catalog(version=1, fetched_at=catalog.fetched_at,
                         models=[CatalogModel.model_validate(m) for m in models.values()],
                         endpoints=[Endpoint.model_validate(e) for e in endpoints.values()])
    except ValidationError as e:
        bad = ", ".join(".".join(str(x) for x in err["loc"]) for err in e.errors())
        raise MergeError(f"a patched value does not fit: {bad}") from e
    return Resolved(merged, provenance)


def staleness(catalog: Catalog, now: datetime) -> list[str]:
    age = (now - catalog.fetched_at).days
    out = []
    if age > STALE_DAYS:
        out.append(f"Endpoint facts are {age} days old: run `observatory catalog sync` "
                   "before choosing candidates.")
    if age > PRICE_STALE_DAYS:
        out.append(f"Catalog prices are {age} days old and may be wrong; "
                   "cost projections use them.")
    return out
