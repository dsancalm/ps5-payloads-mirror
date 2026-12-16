"""Salidas generadas: `payloads.json`, `SHA256SUMS`, README, `prune`, `health` y `validate`."""

from __future__ import annotations

import re
from datetime import datetime
from importlib import import_module

from . import util
from .http import Http
from .paths import (
    CATALOG_SCHEMA_URL,
    CATALOG_TITLE,
    CATALOG_VERSION,
    DEFAULT_CATEGORY,
    FAILURE_WARN_THRESHOLD,
    HEALTH_REFRESH_DAYS,
    ICONS_URL,
    PRUNE_GRACE_HOURS,
    REPO,
    Paths,
)
from .sync import MirrorRelease, download_url

discover_mod = import_module(".discover", __package__)

ICON_COVERAGE_WARN = 0.95  # por debajo, `validate` avisa (no es un error)


def payload_description(slot: dict) -> str:
    """Description upstream or safe neutral fallback for newly discovered entries."""
    description = slot.get("description")
    if isinstance(description, str) and description.strip():
        return description.strip()
    owner = slot.get("author") or slot["key"].split("/")[1]
    return f"Community PS5 payload from {owner}."


def build_outputs(paths: Paths) -> dict:
    catalog = util.read_json(paths.catalog, {"sources": []})
    state = util.read_json(paths.state, {})
    icon_state = util.read_json(paths.icon_state, {})
    store = util.read_json(paths.icons, {}).get("icons", {})
    items = []
    duplicates = discover_mod.duplicate_slots(catalog["sources"], state, discover_mod.fallback_labels(paths))
    for slot in catalog["sources"]:
        record = state.get(slot["id"])
        if slot["status"] != "active" or not record:
            continue
        if slot["id"] in duplicates:
            util.log(
                f"::warning::{slot['id']}: es el mismo fichero que {duplicates[slot['id']]}; no se publica "
                f"(añade skip en sources/manual/overrides.toml para {slot['key']})"
            )
            continue
        item = {
            "id": slot["id"],
            "name": slot["name"],
            "filename": record["filename"],
            "url": download_url(record["filename"]),
            "source": slot["source"],
            "source_direct": record["source_direct"],
            "description": payload_description(slot),
            "version": record["version"],
            "last_update": record["last_update"],
            "category": slot.get("category", DEFAULT_CATEGORY),
            "checksum": record["checksum"],
            "author": slot.get("author", ""),
        }
        icon = icon_state.get(slot["key"], {}).get("key")
        if icon in store:
            item["icon_key"] = icon
        items.append(item)
    items.sort(key=lambda i: (i["last_update"], i["name"].lower()), reverse=True)
    # `version` es la versión del esquema (ver payloads.schema.json). Payload
    # Manager solo extrae los campos que conoce e ignora el resto, así que
    # añadir campos nuevos en la raíz no rompe la compatibilidad.
    document = {
        "name": CATALOG_TITLE,
        "version": CATALOG_VERSION,
        "schema": CATALOG_SCHEMA_URL,
        "icons_url": ICONS_URL,
        "payloads": items,
    }
    # Primero los iconos y luego el catálogo que los referencia; sin claves huérfanas.
    util.write_json(
        paths.icons, {"icons": {k: store[k] for k in sorted({i["icon_key"] for i in items if i.get("icon_key")})}}
    )
    util.write_json(paths.payloads, document)
    util.write_text(
        paths.sums, "".join(f"{i['checksum']}  {i['filename']}\n" for i in sorted(items, key=lambda i: i["filename"]))
    )
    return document


README_TEXT = {
    "en": {
        "header": "| Payload | Version | Description | Updated | Source | Download |",
        "source": "Source",
        "download": "Download",
        "stats": "**{published} payloads published** from {active} active sources ({excluded} excluded); "
        "icon coverage: {icons}/{published} (category icon used when no logo is available). Categories: {categories}.",
        "badges": "[![CI](https://github.com/{repo}/actions/workflows/verify.yml/badge.svg)]"
        "(https://github.com/{repo}/actions) "
        "![payloads](https://img.shields.io/badge/payloads-{published}-blue) "
        "![license](https://img.shields.io/badge/license-MIT-green)",
    },
    "es": {
        "header": "| Payload | Versión | Descripción | Actualizado | Fuente | Descarga |",
        "source": "Fuente",
        "download": "Descargar",
        "stats": "**{published} payloads publicados** de {active} fuentes activas ({excluded} excluidas); "
        "iconos: {icons}/{published} (icono de categoría cuando no hay logo). Categorías: {categories}.",
        "badges": "[![CI](https://github.com/{repo}/actions/workflows/verify.yml/badge.svg)]"
        "(https://github.com/{repo}/actions) "
        "![payloads](https://img.shields.io/badge/payloads-{published}-blue) "
        "![licencia](https://img.shields.io/badge/licencia-MIT-green)",
    },
}


def payload_table(items: list[dict], lang: str) -> str:
    text = README_TEXT[lang]
    rows = [text["header"], "| --- | --- | --- | --- | --- | --- |"]
    for item in items:
        rows.append(
            f"| **{util.cell(item['name'], 60)}** | `{util.cell(item['version'], 40)}` | "
            f"{util.cell(item.get('description')) or '—'} | `{item['last_update']}` | "
            f"[{text['source']}]({item['source']}) | [{text['download']}]({item['url']}) |"
        )
    return "\n".join(rows)


def replace_block(content: str, start: str, end: str, body: str) -> str:
    pattern = re.compile(re.escape(start) + r".*?" + re.escape(end), re.S)
    if not pattern.search(content):
        return content.rstrip("\n") + f"\n\n{start}\n{body}\n{end}\n"
    return pattern.sub(lambda _: f"{start}\n{body}\n{end}", content, count=1)


def render(paths: Paths) -> bool:
    document = util.read_json(paths.payloads, {"payloads": []})
    catalog = util.read_json(paths.catalog, {"counts": {}, "sources": []})
    items = document["payloads"]
    counts = catalog.get("counts", {})
    categories: dict[str, int] = {}
    for item in items:
        categories[item["category"]] = categories.get(item["category"], 0) + 1
    changed = False
    for lang, readme in paths.readmes.items():
        stats = README_TEXT[lang]["stats"].format(
            published=len(items),
            active=counts.get("active", len(items)),
            excluded=counts.get("excluded", 0),
            icons=sum(bool(item.get("icon_key")) for item in items),
            categories=", ".join(f"{k} {v}" for k, v in sorted(categories.items(), key=lambda kv: -kv[1])),
        )
        badges = README_TEXT[lang]["badges"].format(repo=REPO, published=len(items))
        content = readme.read_text(encoding="utf-8") if readme.exists() else "# PS5 Payloads Mirror\n"
        content = replace_block(content, "<!-- BADGES_START -->", "<!-- BADGES_END -->", badges)
        content = replace_block(content, "<!-- STATS_START -->", "<!-- STATS_END -->", stats)
        content = replace_block(content, "<!-- PAYLOADS_START -->", "<!-- PAYLOADS_END -->", payload_table(items, lang))
        updated = util.write_text(readme, content)
        util.log(f"render: {readme.name} " + ("actualizado" if updated else "sin cambios"))
        changed |= updated
    return changed


# ─── prune ──────────────────────────────────────────────────────────


def prune(paths: Paths, http: Http, apply: bool, grace_hours: float = PRUNE_GRACE_HOURS) -> list[str]:
    """Borra de la Release los ficheros que `payloads.json` ya no usa, pero solo
    cuando llevan `grace_hours` sin usarse: raw.githubusercontent sirve el
    catálogo con caché y la PS5 guarda el suyo, así que un fichero recién
    retirado aún puede pedirse. `sources/retired.json` guarda desde cuándo está
    retirado cada fichero y debe publicarse en el mismo commit que `payloads.json`."""
    document = util.read_json(paths.payloads, {"payloads": []})
    wanted = {item["filename"] for item in document["payloads"]}
    if not wanted:
        util.log("prune: catálogo vacío; no borro nada")
        return []
    release = MirrorRelease(http)
    release.load(create=False)
    if not release.release:
        return []
    retired_before = util.read_json(paths.retired, {})
    retired: dict[str, str] = {}
    now = util.now_utc()
    removed, waiting = [], []
    for name, asset in sorted(release.assets.items()):
        if name in wanted:
            continue
        since = retired_before.get(name, now.isoformat())
        try:
            age = (now - datetime.fromisoformat(since)).total_seconds()
        except (TypeError, ValueError):
            since, age = now.isoformat(), 0.0  # fecha rota: cuenta como recién retirado
        if age < grace_hours * 3600:
            retired[name] = since
            waiting.append(name)
            continue
        removed.append(name)
        if apply:
            release.delete(asset)
        else:
            retired[name] = since
    if apply and (retired or paths.retired.exists()):
        util.write_json(paths.retired, dict(sorted(retired.items())))
    util.log(
        f"prune: {len(removed)} ficheros borrados, {len(waiting)} en espera de {grace_hours:g} h"
        + ("" if apply else " (simulación)")
    )
    return removed


# ─── health ─────────────────────────────────────────────────────────


def health(paths: Paths) -> bool:
    report = util.read_json(paths.reports / "sync-report.json", None)
    if not report or not report.get("publish"):
        return False
    catalog = util.read_json(paths.catalog, {"counts": {}})
    payloads = util.read_json(paths.payloads, {"payloads": []})
    failures = util.read_json(paths.failure_state, {})
    old = util.read_json(paths.health, {})
    value = {
        "repository": REPO,
        "last_check": report["finished"],
        "sources_total": catalog["counts"].get("total"),
        "sources_excluded": catalog["counts"].get("excluded"),
        "sources_failing_repeatedly": sum(
            1 for entry in failures.values() if entry.get("failures", 0) >= FAILURE_WARN_THRESHOLD
        ),
        "payloads_published": len(payloads["payloads"]),
        "failed_last_run": report["counts"].get("failed", 0),
        "failures": [{"id": r["id"], "reason": r["reason"]} for r in report["results"] if r["status"] == "failed"],
    }
    same = {k: v for k, v in old.items() if k != "last_check"} == {k: v for k, v in value.items() if k != "last_check"}
    if same and old.get("last_check"):
        try:
            age = util.now_utc() - datetime.fromisoformat(old["last_check"])
        except (TypeError, ValueError):
            age = None
        if age is not None and age.days < HEALTH_REFRESH_DAYS:
            return False
    util.write_json(paths.health, value)
    return True


# ─── validate ───────────────────────────────────────────────────────


def validate(paths: Paths) -> list[str]:
    """Comprueba `payloads.json` contra `payloads.schema.json` antes de publicarlo.

    Devuelve los errores (lista vacía si es válido). Que todo `icon_key` exista
    en `icons.json` también es un error; la cobertura de iconos solo avisa.
    """
    import jsonschema

    schema = util.read_json(paths.root / "payloads.schema.json", None)
    document = util.read_json(paths.payloads, None)
    if schema is None or document is None:
        return ["falta payloads.json o payloads.schema.json"]
    validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())
    errors = [
        f"payloads.json/{'/'.join(str(p) for p in err.absolute_path)}: {err.message}"
        for err in validator.iter_errors(document)
    ]
    icons = util.read_json(paths.icons, {}).get("icons", {})
    items = document.get("payloads") or []
    for item in items:
        if isinstance(item, dict) and item.get("icon_key") and item["icon_key"] not in icons:
            errors.append(f"{item.get('id')}: icon_key {item['icon_key']} no está en icons.json")
    with_icon = sum(1 for item in items if isinstance(item, dict) and item.get("icon_key"))
    if items and with_icon < len(items) * ICON_COVERAGE_WARN:
        util.log(f"::warning::validate: solo {with_icon}/{len(items)} payloads tienen icono")
    for error in errors:
        util.log(f"::error::validate: {error}")
    util.log(f"validate: {len(items)} payloads, {len(errors)} errores")
    return errors
