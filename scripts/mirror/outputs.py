"""Salidas generadas: `payloads.json`, `SHA256SUMS`, README, THIRD-PARTY-NOTICES.md, `prune`, `health` y `validate`."""

from __future__ import annotations

import contextlib
import re
from collections import Counter
from datetime import datetime

from . import published, util
from .github import download_url
from .icons import IconStore, category_fallback_icon
from .licenses import LABELS
from .paths import DEFAULT_CATEGORY, FAILURE_WARN_THRESHOLD, HEALTH_REFRESH_DAYS, PRUNE_GRACE_HOURS, REPO, Paths

ICON_COVERAGE_WARN = 0.95  # por debajo, `validate` avisa (no es un error)


def payload_description(slot: dict) -> str:
    description = slot.get("description")
    if isinstance(description, str) and description.strip():
        return description.strip()
    owner = slot.get("author") or slot["key"].split("/")[1]
    return f"Community PS5 payload from {owner}."


def build_outputs(paths: Paths) -> dict:
    catalog = util.read_json(paths.catalog, {"sources": []})
    state = util.read_json(paths.state, {})
    icon_state = util.read_json(paths.icon_state, {})
    store = IconStore(paths.icons)
    items = []
    selection = published.select(catalog["sources"], state)
    by_id = {s["id"]: s for s in catalog["sources"]}
    for dup, kept in sorted(selection.duplicates.items()):
        util.log(
            f"::notice::{dup}: es el mismo fichero que {kept}; no se publica "
            f"(si no va a cambiar, añade skip en sources/manual/overrides.toml para {by_id[dup]['key']})"
        )
    for slot in selection.slots:
        record = state[slot["id"]]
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
        entry = icon_state.get(slot["key"])
        icon = entry and entry.get("key")
        if entry and icon not in store:
            # Su logo ya no está en icons.json porque no se publicó antes; hasta que `icons`
            # lo vuelva a obtener de su repo, se utiliza el de su categoría.
            icon = store.add(category_fallback_icon(item["category"]))
        if icon:
            item["icon_key"] = icon
        items.append(item)
    items.sort(key=lambda i: (i["last_update"], i["name"].lower()), reverse=True)
    # Payload Manager ignora los campos de la raíz que no conoce.
    document = {
        "name": "PS5 Payloads Mirror (dsancalm)",
        "version": 1,  # versión del esquema de payloads.schema.json
        "schema": "https://raw.githubusercontent.com/dsancalm/ps5-payloads-mirror/main/payloads.schema.json",
        "icons_url": "icons.json",  # relativa a payloads.json: Payload Manager la resuelve contra su URL
        "payloads": items,
    }
    # Primero los iconos y luego el catálogo que los referencia; sin claves huérfanas.
    store.save(i["icon_key"] for i in items if i.get("icon_key"))
    util.write_json(paths.payloads, document)
    retired = util.read_json(paths.retired, {})
    if back := retired.keys() & {i["filename"] for i in items}:
        # Vuelve a publicarse: deja de estar retirado aunque `prune` falle en esta ejecución.
        util.write_json(paths.retired, {k: v for k, v in retired.items() if k not in back})
    util.write_text(
        paths.sums, "".join(f"{i['checksum']}  {i['filename']}\n" for i in sorted(items, key=lambda i: i["filename"]))
    )
    return document


BADGES = (
    "[![CI](https://img.shields.io/github/actions/workflow/status/{repo}/verify.yml?branch=main&label=CI)](https://github.com/{repo}/actions) "
    "![payloads](https://img.shields.io/badge/payloads-{published}-blue) "
    "[![{license}](https://img.shields.io/github/license/{repo}?label={license})](LICENSE)"
)
README_TEXT = {
    "en": {
        "header": "| Payload | Version | Description | Updated | Source | Download |",
        "source": "Source",
        "download": "Download",
        "stats": "**{published} payloads published** from {active} active sources ({excluded} excluded); "
        "icon coverage: {icons}/{published} (category icon used when no logo is available). Categories: {categories}.",
        "license": "license",
    },
    "es": {
        "header": "| Payload | Versión | Descripción | Actualizado | Fuente | Descarga |",
        "source": "Fuente",
        "download": "Descargar",
        "stats": "**{published} payloads publicados** de {active} fuentes activas ({excluded} excluidas); "
        "iconos: {icons}/{published} (icono de categoría cuando no hay logo). Categorías: {categories}.",
        "license": "licencia",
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


LOGO_ORIGIN = {
    "auto": "de su repo",
    "upstream": "del mirror original",
    "manual": "de la URL de `overrides.toml`",
    "fallback": "dibujo propio",
}


def license_table(paths: Paths, items: list[dict]) -> str:
    state = util.read_json(paths.licenses, {})
    icon_state = util.read_json(paths.icon_state, {})
    keys = {s["id"]: s["key"] for s in util.read_json(paths.catalog, {}).get("sources", [])}
    rows, unclear = [], 0
    for item in sorted(items, key=lambda i: i["name"].lower()):
        found = state.get(util.source_key(item["source"]), {}).get("license")
        unclear += found is None or found in LABELS
        icon = icon_state.get(keys.get(item["id"]), {})
        # Si no coincide, build_outputs ha asignado el de su categoría.
        origin = icon.get("origin") if icon.get("key") == item.get("icon_key") else "fallback"
        rows.append(
            f"| [{util.cell(item['name'], 60)}]({item['source']}) | `{util.cell(item['version'], 40)}` | "
            f"{util.cell(item['author'], 40)} | {LABELS.get(found, found) or 'Sin comprobar'} | "
            f"{LOGO_ORIGIN[origin] if item.get('icon_key') else '—'} |"
        )
    header = [
        f"{len(items)} payloads, {unclear} de ellos sin licencia, con licencia desconocida o sin comprobar.",
        "",
        "| Payload | Versión | Autor | Licencia | Logo |",
        "| --- | --- | --- | --- | --- |",
    ]
    return "\n".join(header + rows)


def render(paths: Paths) -> None:
    document = util.read_json(paths.payloads, {"payloads": []})
    items = document["payloads"]
    counts = util.read_json(paths.catalog, {}).get("counts", {})
    categories = Counter(item["category"] for item in items).most_common()
    for lang, readme in paths.readmes.items():
        stats = README_TEXT[lang]["stats"].format(
            published=len(items),
            active=counts.get("active", len(items)),
            excluded=counts.get("excluded", 0),
            icons=sum(bool(item.get("icon_key")) for item in items),
            categories=", ".join(f"{k} {v}" for k, v in categories),
        )
        badges = BADGES.format(repo=REPO, published=len(items), license=README_TEXT[lang]["license"])
        content = readme.read_text(encoding="utf-8") if readme.exists() else "# PS5 Payloads Mirror\n"
        content = replace_block(content, "<!-- BADGES_START -->", "<!-- BADGES_END -->", badges)
        content = replace_block(content, "<!-- STATS_START -->", "<!-- STATS_END -->", stats)
        content = replace_block(content, "<!-- PAYLOADS_START -->", "<!-- PAYLOADS_END -->", payload_table(items, lang))
        util.log(f"render: {readme.name} " + ("actualizado" if util.write_text(readme, content) else "sin cambios"))
    notices = paths.notices.read_text(encoding="utf-8")
    table = license_table(paths, items)
    util.write_text(paths.notices, replace_block(notices, "<!-- LICENSES_START -->", "<!-- LICENSES_END -->", table))


def prune(paths: Paths, release, apply: bool, grace_hours: float = PRUNE_GRACE_HOURS) -> list[str]:
    """Borra de la Release lo que `payloads.json` lleva `grace_hours` sin usar: el catálogo se sirve con
    caché y la PS5 guarda el suyo. `sources/retired.json` va en el mismo commit que `payloads.json`."""
    document = util.read_json(paths.payloads, {"payloads": []})
    wanted = {item["filename"] for item in document["payloads"]}
    if not wanted:
        util.log("prune: catálogo vacío; no borro nada")
        return []
    if not release.load(create=False):
        return []
    retired_before = util.read_json(paths.retired, {})
    retired: dict[str, str] = {}
    now = util.now_utc()
    removed = []
    for name in sorted(release.assets):
        if name in wanted:
            continue
        since = retired_before.get(name, now.isoformat())
        try:
            age = (now - datetime.fromisoformat(since)).total_seconds()
        except (TypeError, ValueError):
            since, age = now.isoformat(), 0.0  # fecha rota: cuenta como recién retirado
        if age < grace_hours * 3600:
            retired[name] = since
            continue
        removed.append(name)
        if apply:
            release.delete(name)
    if apply and (retired or paths.retired.exists()):
        util.write_json(paths.retired, dict(sorted(retired.items())))
    util.log(
        f"prune: {len(removed)} ficheros borrados, {len(retired)} en espera de {grace_hours:g} h"
        + ("" if apply else " (simulación)")
    )
    return removed


def health(paths: Paths) -> bool:
    report = util.read_json(paths.sync_report, None)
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
    with contextlib.suppress(TypeError, ValueError):  # sin fecha o con una rota: se reescribe
        if same and (util.now_utc() - datetime.fromisoformat(old.get("last_check"))).days < HEALTH_REFRESH_DAYS:
            return False
    util.write_json(paths.health, value)
    return True


def validate(paths: Paths) -> list[str]:
    """Errores de `payloads.json` frente al esquema y a `icons.json`; la cobertura de iconos solo avisa."""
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
    store = IconStore(paths.icons)
    items = document.get("payloads") or []
    for item in items:
        if isinstance(item, dict) and item.get("icon_key") and item["icon_key"] not in store:
            errors.append(f"{item.get('id')}: icon_key {item['icon_key']} no está en icons.json")
    with_icon = sum(1 for item in items if isinstance(item, dict) and item.get("icon_key"))
    if items and with_icon < len(items) * ICON_COVERAGE_WARN:
        util.log(f"::warning::validate: solo {with_icon}/{len(items)} payloads tienen icono")
    for error in errors:
        util.log(f"::error::validate: {error}")
    util.log(f"validate: {len(items)} payloads, {len(errors)} errores")
    return errors
