"""Paso `discover`: une los catálogos de los repos de origen en `sources/catalog.json`.

Lee los orígenes (con su copia anterior si fallan) y `sources/manual/`; las
reglas para formar cada fuente están en `slots`.
"""

from __future__ import annotations

import re
import tomllib

from . import github, slots, util
from .http import Http
from .paths import SHRINK_FLOOR, SHRINK_RATIO, Paths


def load_upstreams(paths: Paths) -> list[dict]:
    with open(paths.upstreams, "rb") as stream:
        data = tomllib.load(stream)
    return data.get("upstream", [])


def asset_name_from_url(url: str | None) -> str | None:
    if not isinstance(url, str) or "/releases/download/" not in url:
        return None
    import urllib.parse

    return urllib.parse.unquote(url.rsplit("/", 1)[-1])


def normalize_upstream(document, upstream: dict) -> list[dict]:
    """Convierte el catálogo de un repo de origen a entradas comparables."""
    items = document.get("payloads", []) if isinstance(document, dict) else document
    out = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        key = util.source_key(item.get("source")) or util.source_key(item.get("source_direct"))
        if not key:
            continue
        upstream_asset = asset_name_from_url(item.get("source_direct"))
        url = item.get("url") or ""
        if not upstream_asset and util.source_key(url) == key:
            upstream_asset = asset_name_from_url(url)
        entry = {
            "key": key,
            "source": item.get("source"),
            "id": item.get("id") if upstream.get("ids_are_stable") else None,
            "name": item.get("name"),
            "description": item.get("description"),
            "category": item.get("category"),
            "icon_key": item.get("icon_key") if upstream.get("icons") else None,
            "author": item.get("author"),
            "asset_pattern": item.get("asset_pattern"),
            "extract_file": item.get("extract_file"),
            "include_prereleases": item.get("include_prereleases"),
            "asset_hint": upstream_asset,
            "version_hint": item.get("version"),
        }
        out.append(slots.sanitize({k: v for k, v in entry.items() if v not in (None, "")}, slots.ENTRY_FIELDS))
    out.sort(key=lambda e: e["key"])
    return out


def apply_hint_file(entries: list[dict], hints: dict) -> None:
    """Correcciones tipo atlas (`manual.toml`): asset_pattern y track_prerelease."""
    by_key = {e["key"]: e for e in entries}
    for url, value in hints.items():
        key = util.source_key(url)
        if not key or key not in by_key or not isinstance(value, dict):
            continue
        entry = by_key[key]
        pattern = value.get("asset_pattern")
        if isinstance(pattern, str) and pattern:
            try:
                re.compile(pattern)
            except re.error:
                util.log(f"::warning::asset_pattern inválido en las pistas de {key!r}; lo ignoro")
            else:
                entry["asset_pattern"] = pattern
        if value.get("track_prerelease") is True:
            entry["include_prereleases"] = True


def fetch_upstream(http: Http, upstream: dict, paths: Paths, report: list) -> list[dict]:
    name = upstream["name"]
    snapshot_path = paths.snapshots / f"{name}.json"
    previous = util.read_json(snapshot_path, None)
    try:
        document = http.get_json(upstream["catalog"], use_cache=False)
        entries = normalize_upstream(document, upstream)
    except Exception as err:  # noqa: BLE001 - un origen caído no para el resto
        util.log(f"::warning::{name}: no se pudo leer el catálogo ({err}); uso la copia anterior")
        report.append({"upstream": name, "status": "error", "reason": str(err)})
        return previous["entries"] if previous else []
    if previous and len(previous["entries"]) >= SHRINK_FLOOR and len(entries) < len(previous["entries"]) * SHRINK_RATIO:
        util.log(
            f"::warning::{name}: el catálogo bajó de {len(previous['entries'])} a {len(entries)} "
            "entradas; lo ignoro y uso la copia anterior"
        )
        report.append({"upstream": name, "status": "shrunk", "count": len(entries)})
        return previous["entries"]
    if upstream.get("hints"):
        try:
            apply_hint_file(entries, tomllib.loads(http.get_text(upstream["hints"])))
        except Exception as err:  # noqa: BLE001 - sin pistas se sigue con el catálogo
            util.log(f"::warning::{name}: no se pudieron leer sus correcciones ({err})")
            if previous:
                old = {e["key"]: e for e in previous["entries"]}
                for entry in entries:
                    for fld in ("asset_pattern", "include_prereleases"):
                        if fld in old.get(entry["key"], {}) and fld not in entry:
                            entry[fld] = old[entry["key"]][fld]
    util.write_json(
        snapshot_path, {"upstream": name, "catalog": upstream["catalog"], "count": len(entries), "entries": entries}
    )
    report.append({"upstream": name, "status": "ok", "count": len(entries)})
    return entries


def discover(paths: Paths, http: Http, open_issue: bool = False, issues=None) -> dict:
    """`issues` es el adaptador de issues de `github` (por defecto, el de este repo)."""
    upstreams = load_upstreams(paths)
    overrides = slots.load_overrides(paths)
    previous_doc = util.read_json(paths.catalog, None)
    previous = {s["key"]: s for s in previous_doc["sources"]} if previous_doc else {}
    report: list[dict] = []
    layers = []
    for upstream in sorted(upstreams, key=lambda u: u.get("priority", 99)):
        layers.append((upstream["label"], fetch_upstream(http, upstream, paths, report)))
    additional = util.read_json(paths.additional, [])
    layers.append(("manual", [{"key": k, "source": u} for u in additional if (k := util.source_key(u))]))
    merged = slots.merge(layers, overrides, previous)
    new = []
    if previous_doc is not None:
        for key, slot in merged.items():
            if key not in previous:
                slot["new"] = True
                new.append(slot)
    document = {
        "generated": util.now_utc().isoformat(),
        "upstreams": report,
        "counts": {
            "total": len(merged),
            "active": sum(1 for s in merged.values() if s["status"] == "active"),
            "excluded": sum(1 for s in merged.values() if s["status"] == "excluded"),
        },
        "sources": [{k: v for k, v in s.items() if k != "new"} for s in merged.values()],
    }
    if previous_doc and {k: v for k, v in previous_doc.items() if k != "generated"} == {
        k: v for k, v in document.items() if k != "generated"
    }:
        document["generated"] = previous_doc.get("generated", document["generated"])  # sin cambios, sin commit
    util.write_json(paths.catalog, document)
    util.log(
        f"discover: {document['counts']['total']} fuentes "
        f"({document['counts']['active']} activas, {document['counts']['excluded']} excluidas), "
        f"{len(new)} nuevas"
    )
    if new and open_issue:
        create_new_sources_issue(issues or github.Issues(http), new)
    return {"new": [s["key"] for s in new], **document["counts"]}


def create_new_sources_issue(issues, new: list[dict]) -> None:
    lines = [
        "El paso `discover` ha encontrado fuentes que no estaban en el catálogo.",
        "Las activas se descargan y publican en esta misma ejecución; las excluidas solo se registran.",
        "",
        "| Payload | Repo | Visto en | Estado |",
        "| --- | --- | --- | --- |",
    ]
    for slot in new:
        lines.append(
            f"| {util.cell(slot['name'])} | {util.repo_url(slot['key'], slot.get('source'))} | "
            f"{', '.join(slot['seen_in'])} | {slot['status']} |"
        )
    lines += ["", "Para excluir uno, añádelo a `sources/manual/overrides.toml` con `skip = true`."]
    issues.open(f"Nuevos payloads detectados ({len(new)})", "\n".join(lines))
