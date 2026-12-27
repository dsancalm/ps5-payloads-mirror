"""Paso `licenses`: registra en `sources/licenses.json` la licencia SPDX del repo de cada payload publicado y
avisa con una issue de los que no tienen o no se reconoce. Solo avisa: no excluye ni oculta nada."""

from __future__ import annotations

import re

from . import github, util
from .http import Http, HttpError
from .paths import Paths

# Los dos valores que SPDX reserva para «no hay» y «no se sabe».
NONE, UNKNOWN = "NONE", "NOASSERTION"
LABELS = {NONE: "Sin licencia", UNKNOWN: "Desconocida"}
SPDX_ID = re.compile(r"[A-Za-z0-9.+-]+")  # el valor que envía un forge ajeno acaba en una tabla Markdown


def repo_license(http: Http, key: str) -> str:
    host, owner, repo = key.split("/")
    if host == "github.com":
        found = http.get_json(f"https://api.github.com/repos/{owner}/{repo}").get("license")
        if not found:
            return NONE
        ids = [found.get("spdx_id")]
    else:
        # Solo lo envía Gitea desde la 1.23, y vacío tanto si no hay licencia como si no la reconoce.
        ids = http.get_json(f"https://{host}/api/v1/repos/{owner}/{repo}").get("licenses")
    if not isinstance(ids, list) or not all(isinstance(i, str) and SPDX_ID.fullmatch(i) for i in ids):
        return UNKNOWN
    return ", ".join(ids) or UNKNOWN


def licenses(paths: Paths, http: Http, open_issue: bool = False, issues=None) -> dict:
    previous = util.read_json(paths.licenses, {})
    manual = {
        util.repo_key(s["key"]): s["license"]
        for s in util.read_json(paths.catalog, {"sources": []})["sources"]
        if s.get("license")
    }
    names: dict[str, list[str]] = {}
    for item in util.read_json(paths.payloads, {"payloads": []})["payloads"]:
        names.setdefault(util.source_key(item["source"]), []).append(item["name"])
    state: dict[str, dict] = {}
    for key in sorted(names):
        old = previous.get(key)
        try:
            found = manual.get(key) or repo_license(http, key)
        except Exception as err:  # noqa: BLE001 - un repo caído no detiene el resto
            util.log(f"::warning::{key}: no se pudo mirar su licencia ({err})")
            if old:  # la copia publicada es de cuando el repo existía
                state[key] = old
                continue
            if not (isinstance(err, HttpError) and err.status in (404, 451)):
                continue  # fallo pasajero: queda sin comprobar hasta la siguiente ejecución
            found = UNKNOWN
        state[key] = {"license": found}
        if found in LABELS and old and old.get("warned"):
            state[key]["warned"] = True
    unlicensed = {k: e for k, e in state.items() if e["license"] in LABELS}
    new = [k for k, e in unlicensed.items() if not e.get("warned")]
    if new and open_issue and create_unclear_issue(issues or github.Issues(http), new, names, state):
        for key in new:
            state[key]["warned"] = True
    util.write_json(paths.licenses, state)
    summary = f"licenses: {len(state)} de {len(names)} repos comprobados, {len(unlicensed)} sin licencia o desconocida"
    util.log(f"::warning::{summary}: {', '.join(unlicensed)}" if unlicensed else summary)
    return state


def create_unclear_issue(issues, keys: list[str], names: dict[str, list[str]], state: dict) -> bool:
    lines = [
        "Estos repos tienen payloads publicados y no se encuentra su licencia, o no se reconoce. "
        "Siguen publicados: el mirror solo avisa.",
        "",
        "| Payload | Repo | Licencia |",
        "| --- | --- | --- |",
    ]
    for key in keys:
        payloads = util.no_mentions(util.cell(", ".join(names[key])))
        lines.append(f"| {payloads} | {util.repo_url(key)} | {LABELS[state[key]['license']]} |")
    lines += [
        "",
        'En `sources/manual/overrides.toml`, `license = "MIT"` apunta la licencia si el autor la pone en otro sitio '
        "(por ejemplo, en su README) y `skip = true` deja de publicar el payload. "
        "La lista completa está en `THIRD-PARTY-NOTICES.md`.",
    ]
    return issues.open(f"Payloads sin licencia clara ({len(keys)})", "\n".join(lines))
