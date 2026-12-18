"""Una fuente (slot) del catálogo: cómo se forma a partir de los orígenes, las
correcciones de `sources/manual/overrides.toml` y la ejecución anterior.

Todo es en memoria: `discover` lee los ficheros y llama a `merge`.
Reglas (los tests de `SlotLifecycleTests` las fijan):

- Identidad: la clave `host/owner/repo` en minúsculas.
- El `id` publicado no cambia nunca (Payload Manager guarda favoritos y
  autoload por él); el `id` de una corrección solo se usa en fuentes nuevas.
- Una corrección no da de alta nada, salvo un `skip`, que registra el repo
  como excluido.
- Huérfana: la fuente que ningún origen lista ya. Se conserva con su copia
  (sin `seen_in`), pero no si venía solo de un origen quitado o si estaba
  excluida y su `skip` ya no está. Al quitar una corrección, sus campos
  vuelven al valor anterior a ella (salvo en huérfanas de antes de que el
  catálogo guardara `overridden`: esas se quedan con el valor corregido).
"""

from __future__ import annotations

import re
import tomllib

from . import util
from .paths import DEFAULT_CATEGORY, Paths

HINT_FIELDS = ("asset_pattern", "extract_file", "include_prereleases")
TEXT_FIELDS = ("name", "description", "category", "icon_key", "author")
STRING_FIELDS = ("name", "description", "category", "icon_key", "author", "asset_pattern", "extract_file")
BOOL_FIELDS = ("include_prereleases",)
# Lo que se acepta de un catálogo de origen o de overrides.toml: un nombre que
# es un número o una descripción que es un objeto rompería el resto del pipeline.
# `asset_hint`, `version_hint` y `upstream_id` son campos internos de
# `normalize_upstream`, no los puede poner un override.
ENTRY_FIELDS = (
    (
        "key",
        "source",
        "id",
        "asset_hint",
        "version_hint",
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


def merge(
    layers: list[tuple[str, list[dict]]],
    overrides: dict[str, dict],
    previous: dict[str, dict],
) -> dict[str, dict]:
    """Une las capas por `host/owner/repo` y aplica las correcciones.

    - `layers`: [(etiqueta del origen, entradas)]; el orden es la prioridad.
    - `overrides`: lo que devuelve `load_overrides`.
    - `previous`: las fuentes de la ejecución anterior, por clave.

    Cada fuente guarda en `overridden` el valor que tenía cada campo antes de
    su corrección (None si no tenía), para poder deshacerla en una huérfana.
    El `id` de una corrección solo vale para una fuente nueva (ver assign_ids).
    """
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
    # Huérfanas: las fuentes que ya teníamos no se pierden aunque desaparezcan de
    # los orígenes (el mirror conserva su copia), salvo
    # - las que solo listaba un origen que se ha quitado de upstreams.toml:
    #   quitar un origen quita lo que solo venía de él;
    # - las excluidas cuyo `skip` ya no está: no tienen copia que conservar, y
    #   sin esto volverían como activas al quitar el skip.
    labels = {label for label, _ in layers}
    # Huérfanas de un catálogo anterior a `overridden`: ya no se sabe qué valor
    # tenían antes de su corrección, así que no se puede deshacer.
    unknown_original: set[str] = set()
    for key, old in previous.items():
        if key in merged:
            continue
        if old.get("seen_in") and not labels & set(old["seen_in"]):
            continue
        if old.get("status") == "excluded" and overrides.get(key, {}).get("skip") is not True:
            continue
        slot = {k: v for k, v in old.items() if k not in ("status", "reason", "new", "overridden")}
        # Lo que puso una corrección vuelve al valor que tenía antes de ella: si la
        # corrección sigue en overrides.toml, se aplica otra vez justo debajo.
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
            # Una corrección no da de alta nada (para eso está additional.json): si no,
            # un payload de un origen que se quita seguiría vivo por su override.
            continue
        # Un skip de un repo que no lista nadie lo registra como excluido (sin origen).
        slot = merged.setdefault(key, {"key": key, "seen_in": [], "hints": []})
        for fld, value in override.items():
            if fld in ("skip", "reason") or not override_field_ok(fld, value):
                continue
            # El id va aparte (ver assign_ids). En una huérfana de un catálogo antiguo,
            # un valor igual al de la corrección es que ya estaba corregido: original desconocido.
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
            candidate = f"{wanted}-{n}"
            n += 1
        slot["id"] = candidate
        taken.add(candidate)
