"""Cómo se forma cada fuente (slot) desde los orígenes, overrides.toml y la ejecución anterior.
Las reglas (id inmutable, correcciones, huérfanas) están en CONTEXT.md y las fijan `SlotLifecycleTests`."""

from __future__ import annotations

import re
import tomllib

from . import util
from .paths import DEFAULT_CATEGORY, Paths

# Lo que se acepta de un catálogo de origen o de overrides.toml, con su tipo: un
# nombre que es un número rompería el resto del pipeline.
STRING_FIELDS = ("name", "description", "category", "icon_key", "author", "asset_pattern", "extract_file")
BOOL_FIELDS = ("include_prereleases",)
OVERRIDE_FIELDS = ("id",) + STRING_FIELDS + BOOL_FIELDS
# `asset_hint`, `version_hint` y `upstream_id` los pone `normalize_upstream`; un override no.
ENTRY_FIELDS = ("key", "source", "asset_hint", "version_hint", "upstream_id") + OVERRIDE_FIELDS


def valid_field(name: str, value) -> bool:
    return isinstance(value, bool if name in BOOL_FIELDS else str)


def override_field_ok(name: str, value) -> bool:
    if name == "skip":
        return isinstance(value, bool)
    if name == "reason":
        return isinstance(value, str)
    if name == "icon":
        return value is False or isinstance(value, str)
    return name in OVERRIDE_FIELDS and valid_field(name, value)


def sanitize(entry: dict, fields) -> dict:
    return {k: v for k, v in entry.items() if k in fields and valid_field(k, v)}


def load_overrides(paths: Paths) -> dict[str, dict]:
    if not paths.overrides.exists():
        return {}
    raw = tomllib.loads(paths.overrides.read_bytes().decode())
    out = {}
    for key, value in raw.items():
        norm = util.source_key(key if "://" in key else "https://" + key)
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


def merge(
    layers: list[tuple[str, list[dict]]],
    overrides: dict[str, dict],
    previous: dict[str, dict],
) -> dict[str, dict]:
    """Une las capas (en orden de prioridad) por clave y aplica las correcciones. `overridden` guarda
    el valor de cada campo antes de su corrección (None si no tenía) para poder deshacerla en una huérfana."""
    merged: dict[str, dict] = {}
    for label, entries in layers:
        for entry in entries:
            key = entry["key"]
            slot = merged.setdefault(key, {"key": key, "seen_in": [], "hints": []})
            if label not in slot["seen_in"]:
                slot["seen_in"].append(label)
            for fld in STRING_FIELDS + BOOL_FIELDS + ("source",):
                if entry.get(fld) not in (None, "") and fld not in slot:
                    slot[fld] = entry[fld]
            if entry.get("id") and "upstream_id" not in slot:
                slot["upstream_id"] = entry["id"]
            if entry.get("asset_hint"):
                slot["hints"].append({"asset": entry["asset_hint"], "version": entry.get("version_hint")})
    # Huérfanas: se conservan, salvo si solo las listaba un origen quitado o si estaban
    # excluidas y su `skip` ya no está (volverían como activas).
    labels = {label for label, _ in layers}
    unknown_original: set[str] = set()  # huérfanas anteriores a `overridden`: no se puede deshacer
    for key, old in previous.items():
        if key in merged:
            continue
        if old.get("seen_in") and not labels & set(old["seen_in"]):
            continue
        if old.get("status") == "excluded" and overrides.get(key, {}).get("skip") is not True:
            continue
        slot = {k: v for k, v in old.items() if k not in ("status", "reason", "overridden")}
        if "overridden" not in old:
            unknown_original.add(key)
        for fld, original in (old.get("overridden") or {}).items():
            if original is None:
                slot.pop(fld, None)
            else:
                slot[fld] = original
        slot["seen_in"] = []
        merged[key] = {k: v for k, v in slot.items() if k not in ENTRY_FIELDS or valid_field(k, v)}
    for key, override in overrides.items():
        skip = override.get("skip") is True  # `skip = "false"` no excluye: se avisa al cargar
        if key not in merged and not skip:
            continue  # una corrección no da de alta nada: un origen quitado seguiría vivo
        slot = merged.setdefault(key, {"key": key, "seen_in": [], "hints": []})
        for fld, value in override.items():
            if fld in ("skip", "reason") or not override_field_ok(fld, value):
                continue
            # El id va aparte (assign_ids); en una huérfana antigua, un valor igual ya estaba corregido.
            if fld != "id" and not (key in unknown_original and slot.get(fld) == value):
                slot.setdefault("overridden", {}).setdefault(fld, slot.get(fld))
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
            candidate = f"{wanted[: 126 - len(str(n))]}-{n}"
            n += 1
        slot["id"] = candidate
        taken.add(candidate)
