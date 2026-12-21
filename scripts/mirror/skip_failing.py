"""Paso `skip-failing` (tarea diaria): resuelve las issues de fallos repetidos que abre `sync`.

- El payload sigue fallando y su issue lleva 7 días abierta: se excluye con `skip = true` en overrides.toml.
- Ha vuelto a funcionar, ya está excluido o ya no está en el catálogo: se cierra la issue.
- Si no, no se toca nada.

Va en dos pasos para no cerrar nada que no esté en main: sin `--close` solo edita overrides.toml; el
workflow hace commit y push, y luego `--close` cierra las issues ya resueltas."""

from __future__ import annotations

import json
import re
import tomllib
from datetime import datetime, timedelta

from . import slots, util
from .paths import SKIP_AFTER_DAYS, Paths
from .sync import FAILING_ISSUE_TITLE

BOT = "github-actions[bot]"  # cualquiera puede abrir una issue con ese título: solo valen las de `sync`
SECTION = "# Excluidas por la tarea diaria de fallos repetidos (skip-failing.yml)."

COMMENTS = {
    "skipped": (
        "Está excluido con `skip = true` en `sources/manual/overrides.toml`. Si se acaba de excluir, deja de "
        "publicarse en la próxima ejecución del mirror y `prune` borra su binario de la Release 24 h después. "
        "Para recuperarlo, quita ese `skip`."
    ),
    "recovered": "Ha vuelto a funcionar, así que se cierra sin excluirlo.",
    "gone": "Ya no está en el catálogo del mirror, así que se cierra sin tocar `overrides.toml`.",
}


def plan(paths: Paths, open_issues: list[dict], now: datetime) -> dict[str, tuple[str | None, list[dict]]]:
    """Por id: (acción, sus issues). Acción: `skip`, una clave de COMMENTS o None (esperar)."""
    catalog = util.read_json(paths.catalog, None)
    if not catalog:  # sin catálogo todo parecería «ya no está» y se cerrarían todas
        raise SystemExit("falta sources/catalog.json")
    by_id = {s["id"]: s for s in catalog["sources"]}
    failures = util.read_json(paths.failure_state, {})
    overrides = slots.load_overrides(paths)
    grouped: dict[str, list[dict]] = {}
    for issue in open_issues:
        title = issue.get("title") or ""
        if (issue.get("user") or {}).get("login") == BOT and title.startswith(FAILING_ISSUE_TITLE):
            grouped.setdefault(title.removeprefix(FAILING_ISSUE_TITLE).strip(), []).append(issue)
    out = {}
    for slot_id, issues in sorted(grouped.items()):
        slot = by_id.get(slot_id)
        entry = failures.get(slot_id) or {}
        # La edad cuenta desde la issue más reciente: una anterior puede ser de una racha que ya acabó.
        newest = max(datetime.fromisoformat(i["created_at"].replace("Z", "+00:00")) for i in issues)
        if slot is None:
            action = "gone"
        elif (overrides.get(slot["key"]) or {}).get("skip") is True:
            action = "skipped"
        elif not entry.get("warned"):  # sin racha avisada: la de la issue acabó con un éxito
            action = "recovered"
        elif now - newest >= timedelta(days=SKIP_AFTER_DAYS) and _failed_since(entry, newest):
            action = "skip"
        else:
            action = None
        out[slot_id] = (action, issues)
    return out


def _failed_since(entry: dict, opened: datetime) -> bool:
    """Ha habido un fallo de verdad 7 días después de abrir la issue. Si `sync` deja de escribir
    failure-state.json o la fuente solo da errores pasajeros, `warned` se queda puesto sin decir nada."""
    last = entry.get("last_failure")
    return bool(last) and datetime.fromisoformat(last) >= opened + timedelta(days=SKIP_AFTER_DAYS)


def _toml_string(text: str) -> str:
    # Sin caracteres de control, json.dumps solo escapa `"` y `\`, igual que una cadena básica de TOML.
    return json.dumps(re.sub(r"[\x00-\x1f\x7f]", " ", text), ensure_ascii=False)


def add_skip(text: str, key: str, reason: str) -> str:
    """Añade `skip = true` y `reason` a la corrección de `key`, o una corrección nueva al final."""
    raw = tomllib.loads(text)
    existing = next((k for k in raw if util.source_key(k if "://" in k else "https://" + k) == key), None)
    lines = f"skip = true\nreason = {_toml_string(reason)}\n"
    if existing is None:
        text = text if text.endswith("\n") or not text else text + "\n"
        if SECTION not in text:
            text += f"\n{SECTION}\n"
        return text + f"[{_toml_string(key)}]\n{lines}"
    if {"skip", "reason"} & set(raw[existing]):  # `skip = false` o un `reason` suelto: decisión a mano
        util.log(f"::warning::overrides.toml: {existing!r} ya tiene skip o reason; no lo toco")
        return text
    header = re.compile(rf"^\[\s*([\"']){re.escape(existing)}\1\s*\][^\n]*(?:\n|\Z)", re.MULTILINE)
    match = header.search(text)
    if not match:  # tabla en línea o con claves con puntos: mejor a mano que tocar algo que no se entiende
        util.log(f"::warning::overrides.toml: no encuentro la cabecera de {existing!r}; no lo toco")
        return text
    head = text[: match.end()] if text[: match.end()].endswith("\n") else text[: match.end()] + "\n"
    return head + lines + text[match.end() :]


def skip_failing(paths: Paths, issues, close: bool = False, now: datetime | None = None) -> int:
    """Devuelve 1 si alguna issue no se pudo cerrar (el workflow sale en rojo y se reintenta al día siguiente)."""
    now = now or util.now_utc()
    planned = plan(paths, issues.list_open(), now)
    if not close:
        by_id = {s["id"]: s for s in util.read_json(paths.catalog, {})["sources"]}
        failures = util.read_json(paths.failure_state, {})
        text = paths.overrides.read_text(encoding="utf-8") if paths.overrides.exists() else ""
        skipped = []
        for slot_id, (action, found) in planned.items():
            if action != "skip":
                continue
            issue = max(found, key=lambda i: i["created_at"])
            error = " ".join(failures[slot_id].get("last_error", "").split())[:200]
            reason = f"fallos repetidos desde la issue #{issue['number']} ({issue['created_at'][:10]}): {error}"
            edited = add_skip(text, by_id[slot_id]["key"], reason)
            if edited != text:
                text = edited
                skipped.append(slot_id)
        if skipped:
            parsed = slots.parse_overrides(text)  # si el TOML no sale bien, no se escribe
            for slot_id in skipped:
                if parsed.get(by_id[slot_id]["key"], {}).get("skip") is not True:
                    raise ValueError(f"overrides.toml: el skip de {slot_id} no se ha quedado puesto")
            util.write_text(paths.overrides, text)
            util.log("excluidos por fallos repetidos: " + ", ".join(skipped))
        return 0
    errors = 0
    for slot_id, (action, found) in planned.items():
        if action not in COMMENTS:
            continue
        for issue in found:
            try:
                issues.close(
                    issue["number"],
                    COMMENTS[action] + "\n\n_Cerrada por la tarea diaria `skip-failing`._",
                    "completed" if action == "recovered" else "not_planned",
                )
            except Exception as err:  # noqa: BLE001 - una issue que no se cierra no frena las demás
                util.log(f"::error::no se pudo cerrar la issue #{issue['number']} ({slot_id}): {err}")
                errors += 1
                continue
            util.log(f"issue #{issue['number']} cerrada ({slot_id}: {action})")
    return 1 if errors else 0
