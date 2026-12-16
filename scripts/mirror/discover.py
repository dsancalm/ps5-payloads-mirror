"""Paso `discover`: une los catálogos de los repos de origen en `sources/catalog.json`.

También aplica las correcciones manuales (`sources/manual/`).
"""

from __future__ import annotations

import json
import re
import tomllib
from datetime import datetime, timedelta, timezone

from . import util
from .http import Http, HttpError
from .paths import (
    DEFAULT_CATEGORY,
    REPO,
    SHRINK_FLOOR,
    SHRINK_RATIO,
    Paths,
)

HINT_FIELDS = ("asset_pattern", "extract_file", "include_prereleases")
TEXT_FIELDS = ("name", "description", "category", "icon_key", "author")
STRING_FIELDS = ("name", "description", "category", "icon_key", "author", "asset_pattern", "extract_file")
BOOL_FIELDS = ("include_prereleases",)
# Lo que se acepta de un catálogo de origen o de overrides.toml: un nombre que
# es un número o una descripción que es un objeto rompería el resto del pipeline.
# `asset_hint`, `version_hint` y `upstream_*` son campos internos de
# `normalize_upstream`, no los puede poner un override.
ENTRY_FIELDS = (
    (
        "key",
        "source",
        "id",
        "asset_hint",
        "version_hint",
        "upstream_updated",
        "upstream_checksum",
        "upstream_id",
    )
    + STRING_FIELDS
    + BOOL_FIELDS
)
OVERRIDE_FIELDS = ("id",) + STRING_FIELDS + BOOL_FIELDS


def valid_field(name: str, value) -> bool:
    """Solo se guardan campos con el tipo esperado; el resto se descarta."""
    if name in BOOL_FIELDS:
        return isinstance(value, bool)
    return isinstance(value, str)


def override_field_ok(name: str, value) -> bool:
    """Lo que `merge` aplica de un override; el resto se ignora (con aviso al cargar)."""
    if name == "skip":
        return isinstance(value, bool)
    if name == "reason":
        return isinstance(value, str)
    if name == "icon":
        return value is False or isinstance(value, str)
    return name in OVERRIDE_FIELDS and valid_field(name, value)


def sanitize(entry: dict, fields) -> dict:
    return {k: v for k, v in entry.items() if k in fields and valid_field(k, v)}


def load_upstreams(paths: Paths) -> list[dict]:
    with open(paths.upstreams, "rb") as stream:
        data = tomllib.load(stream)
    return data.get("upstream", [])


def load_overrides(paths: Paths) -> dict[str, dict]:
    if not paths.overrides.exists():
        return {}
    with open(paths.overrides, "rb") as stream:
        raw = tomllib.load(stream)
    out = {}
    for key, value in raw.items():
        norm = util.source_key("https://" + key) if "://" not in key else util.source_key(key)
        if not norm:
            raise ValueError(f"overrides.toml: clave no válida {key!r}")
        if not isinstance(value, dict):
            raise ValueError(f"overrides.toml: {key!r} debe ser una tabla")
        for fld, fld_value in value.items():
            if not override_field_ok(fld, fld_value):
                util.log(
                    f"::warning::overrides.toml: {key!r}: {fld!r} = {fld_value!r} no es un campo válido; lo ignoro"
                )
        pattern = value.get("asset_pattern")
        if isinstance(pattern, str):
            try:
                re.compile(pattern)
            except re.error as err:
                raise ValueError(f"overrides.toml: asset_pattern de {key!r} no compila ({err})") from None
        out[norm] = value
    return out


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
        if upstream.get("fallback"):
            # Solo hacen falta para filtrar un origen de reserva (ver `fallback_entries`).
            entry["upstream_updated"] = item.get("last_update")
            checksum = item.get("checksum")
            # Un dato raro en una entrada no debe tumbar todo el origen.
            entry["upstream_checksum"] = checksum.lower() if isinstance(checksum, str) else None
        out.append(sanitize({k: v for k, v in entry.items() if v not in (None, "")}, ENTRY_FIELDS))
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


def is_recent(stamp, max_age_days: float, now: datetime) -> bool:
    """`stamp` (fecha o fecha y hora ISO) no tiene más de `max_age_days` días."""
    if not isinstance(stamp, str) or not stamp:
        return False
    try:
        when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return False
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    if when > now + timedelta(hours=1):
        return False  # una fecha futura es un dato erróneo, no un payload «recién actualizado»
    # Por días naturales (UTC): «de hace 15 días o menos» incluye todo el día 15.
    return (now.date() - when.astimezone(timezone.utc).date()).days <= max_age_days


def fallback_entries(
    entries: list[dict], upstream: dict, other_keys: set[str], checksum_owner: dict[str, str], now: datetime
) -> list[dict]:
    """Filtra un origen de reserva (`fallback = true` en upstreams.toml):
    - no aporta nada a un payload que ya está en otro origen o en las altas manuales;
    - no trae un binario que ya publicamos con otro repo (repo renombrado);
    - con `max_age_days`, solo entra lo que su autor ha actualizado en ese plazo."""
    max_age = upstream.get("max_age_days")
    out = []
    for entry in entries:
        key = entry["key"]
        if key in other_keys:
            continue
        owner = checksum_owner.get(entry.get("upstream_checksum") or "")
        if owner and owner != key:
            continue
        if max_age is not None and not is_recent(entry.get("upstream_updated"), max_age, now):
            continue
        out.append({k: v for k, v in entry.items() if k not in ("upstream_updated", "upstream_checksum")})
    return out


def fallback_only(slot: dict, transient: set[str]) -> bool:
    """La fuente solo la lista algún origen de reserva (`transient` son sus etiquetas)."""
    return bool(slot.get("seen_in")) and set(slot["seen_in"]) <= transient


def merge(
    layers: list[tuple[str, list[dict]]],
    overrides: dict[str, dict],
    previous: dict[str, dict],
    transient: set[str] = frozenset(),
) -> dict[str, dict]:
    """Une las capas por `host/owner/repo`. El orden de `layers` es la prioridad.
    `transient` son las etiquetas de los orígenes de reserva: lo que solo venía
    de ellos desaparece en cuanto deja de aparecer (o caduca), en vez de quedarse."""
    merged: dict[str, dict] = {}
    for label, entries in layers:
        for entry in entries:
            key = entry["key"]
            slot = merged.setdefault(key, {"key": key, "seen_in": [], "hints": []})
            if label not in slot["seen_in"]:
                slot["seen_in"].append(label)
            for fld in TEXT_FIELDS + HINT_FIELDS + ("source",):
                if entry.get(fld) not in (None, "") and fld not in slot:
                    slot[fld] = entry[fld]
            if entry.get("id") and "upstream_id" not in slot:
                slot["upstream_id"] = entry["id"]
            if entry.get("asset_hint"):
                slot["hints"].append({"asset": entry["asset_hint"], "version": entry.get("version_hint")})
    # Las fuentes que ya teníamos no se pierden aunque desaparezcan de los orígenes.
    for key, old in previous.items():
        if key not in merged:
            if fallback_only(old, transient):
                continue
            slot = {k: v for k, v in old.items() if k not in ("status", "reason", "new")}
            slot["seen_in"] = []
            merged[key] = {k: v for k, v in slot.items() if k not in ENTRY_FIELDS or valid_field(k, v)}
    for key, override in overrides.items():
        skip = override.get("skip") is True  # `skip = "false"` no excluye: se avisa al cargar
        if key not in merged and not skip:
            # Una corrección no da de alta nada (para eso está additional.json): si no,
            # un payload de un origen de reserva que caduca seguiría vivo por su override.
            continue
        slot = merged.setdefault(key, {"key": key, "seen_in": ["manual"], "hints": []})
        for fld, value in override.items():
            if fld in ("skip", "reason"):
                continue
            if override_field_ok(fld, value):
                slot[fld] = value
        if skip:
            reason = override.get("reason")
            slot["status"] = "excluded"
            slot["reason"] = reason if isinstance(reason, str) else "excluido a mano"
    for slot in merged.values():
        slot.setdefault("status", "active")
        if not slot.get("name"):
            slot["name"] = slot["key"].rsplit("/", 1)[-1]
        slot["source"] = util.repo_url(slot["key"], slot.get("source")) + "/releases"
        slot.setdefault("category", DEFAULT_CATEGORY)
        slot.setdefault("author", slot["key"].split("/")[1])
    assign_ids(merged, previous)  # antes de tocar los nombres: el id sale del nombre original
    disambiguate_names(merged)
    return dict(sorted(merged.items()))


def disambiguate_names(merged: dict[str, dict]) -> None:
    """Dos fuentes activas con el mismo nombre (forks, reescrituras) no se
    distinguen en Payload Manager: a cada una se le añade su autor."""
    groups: dict[str, list[dict]] = {}
    for slot in merged.values():
        if slot["status"] == "active":
            groups.setdefault(slot["name"].strip().lower(), []).append(slot)
    for slots in groups.values():
        if len(slots) < 2:
            continue
        for slot in slots:
            owner = slot.get("author") or slot["key"].split("/")[1]
            suffix = f" ({owner})"
            if not slot["name"].endswith(suffix):
                slot["name"] = slot["name"].strip() + suffix


def assign_ids(merged: dict[str, dict], previous: dict[str, dict]) -> None:
    """Un `id` publicado no cambia nunca: Payload Manager guarda favoritos y
    autoload por él. Orden: el que ya teníamos, el de override, el del original."""
    taken: set[str] = set()
    pending = []
    for key, slot in sorted(merged.items()):
        old = previous.get(key, {}).get("id")
        if old and old not in taken:
            slot["id"] = old
            taken.add(old)
        else:
            pending.append(slot)
    # primero los que traen id explícito, para que ganen su nombre
    pending.sort(key=lambda s: (0 if s.get("id") else 1 if s.get("upstream_id") else 2, s["key"]))
    for slot in pending:
        wanted = util.slug(slot.get("id") or slot.get("upstream_id") or slot["name"])
        candidate = wanted
        if candidate in taken:
            candidate = util.slug(f"{wanted}-{slot['key'].split('/')[1]}")
        n = 2
        while candidate in taken:
            candidate = f"{wanted}-{n}"
            n += 1
        slot["id"] = candidate
        taken.add(candidate)


def discover(paths: Paths, http: Http, open_issue: bool = False) -> dict:
    upstreams = load_upstreams(paths)
    overrides = load_overrides(paths)
    previous_doc = util.read_json(paths.catalog, None)
    previous = {s["key"]: s for s in previous_doc["sources"]} if previous_doc else {}
    report: list[dict] = []
    layers = []
    fallbacks = []
    for upstream in sorted(upstreams, key=lambda u: u.get("priority", 99)):
        entries = fetch_upstream(http, upstream, paths, report)
        if upstream.get("fallback"):
            fallbacks.append((upstream, entries))
        else:
            layers.append((upstream["label"], entries))
    additional = util.read_json(paths.additional, [])
    layers.append(("manual", [{"key": k, "source": u} for u in additional if (k := util.source_key(u))]))
    # Los orígenes de reserva van al final y solo para lo que nadie más tiene.
    transient = {u["label"] for u, _ in fallbacks}
    other_keys = {e["key"] for _, entries in layers for e in entries}
    # Lo que ya conservábamos de otros orígenes (aunque ya no lo listen) tampoco se toca.
    other_keys |= {k for k, s in previous.items() if not fallback_only(s, transient)}
    state = util.read_json(paths.state, {})
    checksum_owner = {
        state[s["id"]]["checksum"]: s["key"]
        for s in previous.values()
        if s.get("status") == "active" and s.get("id") in state
    }
    now = util.now_utc()
    for upstream, entries in fallbacks:
        kept = fallback_entries(entries, upstream, other_keys, checksum_owner, now)
        layers.append((upstream["label"], kept))
        other_keys |= {e["key"] for e in kept}
    merged = merge(layers, overrides, previous, transient)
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
        create_new_sources_issue(http, new)
    return {"new": [s["key"] for s in new], **document["counts"]}


def create_sync_issue(http: Http, title: str, body: str) -> bool:
    """Abre una issue en este repo; si no se puede, deja un aviso en el log."""
    try:
        http.request(
            "POST",
            f"https://api.github.com/repos/{REPO}/issues",
            data=json.dumps({"title": title, "body": body}).encode(),
            headers={"Content-Type": "application/json"},
        )
        util.log(f"issue creada: {title}")
        return True
    except HttpError as err:
        util.log(f"::warning::no se pudo crear la issue: {err}")
        return False


def create_new_sources_issue(http: Http, new: list[dict]) -> None:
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
    create_sync_issue(http, f"Nuevos payloads detectados ({len(new)})", "\n".join(lines))


def fallback_labels(paths: Paths) -> set[str]:
    if not paths.upstreams.exists():
        return set()
    return {u["label"] for u in load_upstreams(paths) if u.get("fallback")}


def duplicate_slots(sources: list[dict], state: dict, transient: set[str] = frozenset()) -> dict[str, str]:
    """Fuentes activas que publican exactamente el mismo binario (p. ej. un repo
    renombrado que sigue en el catálogo con su nombre viejo). Devuelve
    {id_descartado: id_que_se_queda}. Se queda la fuente cuyo repo es el que
    aloja de verdad el fichero; si no, la que siguen más catálogos de origen.
    Lo que solo viene de un origen de reserva (`transient`) pierde siempre."""
    by_checksum: dict[str, list[dict]] = {}
    for slot in sources:
        record = state.get(slot["id"])
        if slot["status"] == "active" and record:
            by_checksum.setdefault(record["checksum"], []).append(slot)
    out = {}
    for slots in by_checksum.values():
        if len(slots) < 2:
            continue

        def rank(slot):
            hosted_here = util.source_key(state[slot["id"]].get("source_direct")) == slot["key"]
            return (fallback_only(slot, transient), not hosted_here, -len(slot.get("seen_in", [])), slot["key"])

        keep, *rest = sorted(slots, key=rank)
        for slot in rest:
            out[slot["id"]] = keep["id"]
    return out
