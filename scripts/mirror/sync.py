"""Paso `sync`: descarga, verifica y publica cada payload en la Release propia.

Los payloads se procesan en paralelo (es I/O puro) y cada subida se hace por
streaming desde el disco, sin cargar el binario entero en memoria.

También lleva el registro de fallos seguidos por fuente
(`sources/failure-state.json`): tras `FAILURE_WARN_THRESHOLD` fallos abre una
issue de aviso. Nunca excluye fuentes ni borra binarios: un payload que falla
sigue publicado con su última copia buena.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from . import github, published, util
from .github import asset_digest
from .http import RETRYABLE, Http, HttpError
from .paths import (
    FAILURE_WARN_THRESHOLD,
    MAX_DOWNLOAD,
    PAYLOAD_EXTS,
    SYNC_WORKERS,
    Paths,
)

MAX_ZIP_MEMBERS = 10_000
MAX_ZIP_RATIO = 1000  # descomprimido/comprimido: más es una zip bomb
MAX_ZIP_TOTAL = 2 * MAX_DOWNLOAD  # descomprimido total máximo de un ZIP
MAX_RELEASE_PAGES = 10  # un origen que ignora `page` no debe dejar el sync en bucle
PAGE_SIZE = 30


def api_base(key: str) -> tuple[str, str]:
    host, owner, repo = key.split("/")
    if host == "github.com":
        return "github", f"https://api.github.com/repos/{owner}/{repo}"
    return "gitea", f"https://{host}/api/v1/repos/{owner}/{repo}"


def latest_release(http: Http, key: str, include_prereleases: bool) -> dict:
    """La release más reciente publicada. Se lee la lista (la más nueva primero)
    y no el endpoint `latest`, que algunos Forgejo no tienen y que en GitHub
    puede apuntar a una release antigua marcada a mano. Se pagina porque un
    autor con muchas pre-releases seguidas puede dejar la última estable fuera
    de la primera página."""
    kind, base = api_base(key)
    saw_published = False
    for page in range(1, MAX_RELEASE_PAGES + 1):
        url = (
            f"{base}/releases?per_page={PAGE_SIZE}&page={page}"
            if kind == "github"
            else f"{base}/releases?limit={PAGE_SIZE}&page={page}"
        )
        releases = http.get_json(url)
        if not isinstance(releases, list):
            raise LookupError("respuesta inesperada de la API de releases")
        listed = [r for r in releases if isinstance(r, dict) and not r.get("draft")]
        saw_published = saw_published or bool(listed)
        for release in listed:
            if include_prereleases or not release.get("prerelease"):
                return release
        if len(releases) < PAGE_SIZE:
            break
    if saw_published:
        raise LookupError("solo hay pre-releases (añade include_prereleases si se quieren)")
    raise LookupError("no hay releases publicadas")


BUILD_NUMBER_TAG = re.compile(r"^\d{9,}$")  # p. ej. el id de una ejecución de GitHub Actions


def release_date(rel: dict) -> str:
    return (rel.get("published_at") or rel.get("created_at") or "")[:10]


def release_version(rel: dict) -> str:
    """La etiqueta de la release, salvo que sea un número de build largo como
    `48007192576`, que no dice nada a quien lo lee: entonces su fecha (AAAA.MM.DD)."""
    tag = (rel.get("tag_name") or "").strip()
    date = release_date(rel).replace("-", ".")
    if BUILD_NUMBER_TAG.match(tag) and date:
        return date
    return tag or (rel.get("name") or "").strip() or "0"


def is_payload_name(name: str) -> bool:
    return name.lower().endswith(PAYLOAD_EXTS)


NOISE_WORDS = ("helper", "stub", "diag", "debug", "test", "offsets", "restore", "installer", "uninstall")


def score_asset(name: str, slot: dict, preferred_ext: str) -> float:
    low = name.lower()
    context = f"{slot['key']} {slot.get('name', '')}".lower()
    score = 0.0
    if low.endswith(preferred_ext):
        score += 5
    if "ps5" in low or "prospero" in low:
        score += 10
    if "ps4" in low or "orbis" in low:
        score -= 10
    for word in NOISE_WORDS:
        if word in low and word not in context:
            score -= 8
    for word in set(re.findall(r"[a-z0-9]+", context)):
        if (
            len(word) > 2
            and word not in {"ps5", "ps4", "com", "github", "payload", "release", "releases"}
            and word in low
        ):
            score += 3
    return score - len(name) / 100


def hint_regex(asset: str, version: str | None) -> re.Pattern | None:
    """`ps5upload-13.1.20.elf` + `v13.1.20` -> /^ps5upload\\-.+\\.elf$/"""
    if not version:
        return None
    for candidate in (version, version.lstrip("vV")):
        if candidate and candidate in asset:
            before, _, after = asset.partition(candidate)
            return re.compile("^" + re.escape(before) + ".+?" + re.escape(after) + "$", re.I)
    return None


def pick_asset(
    assets: list[dict], slot: dict, previous_asset: str | None = None, previous_version: str | None = None
) -> dict | None:
    names = {a["name"]: a for a in assets}
    usable = [a for a in assets if is_payload_name(a["name"]) or a["name"].lower().endswith(".zip")]
    pattern = slot.get("asset_pattern")
    if pattern:
        try:
            rx = re.compile(pattern, re.I)
        except re.error as err:
            raise ValueError(f"asset_pattern no válido ({err})") from None
        matches = [a for a in assets if rx.search(a["name"])]
        if not matches:
            return None
        usable = matches
    hints = []
    if previous_asset:
        hints.append({"asset": previous_asset, "version": previous_version})
    hints += slot.get("hints", [])
    for hint in hints:
        if hint["asset"] in names and names[hint["asset"]] in usable:
            return names[hint["asset"]]
        rx = hint_regex(hint["asset"], hint.get("version"))
        if rx:
            found = [a for a in usable if rx.match(a["name"])]
            if len(found) == 1:
                return found[0]
    preferred = ".elf"
    for hint in hints:
        if hint["asset"].lower().endswith(".bin"):
            preferred = ".bin"
            break
    direct = [a for a in usable if is_payload_name(a["name"])]
    pool = direct or [a for a in usable if a["name"].lower().endswith(".zip")]
    if not pool:
        return None
    best = max(pool, key=lambda a: score_asset(a["name"], slot, preferred))
    if not pattern and score_asset(best["name"], slot, preferred) < -1:
        return None
    return best


def extract_from_zip(archive: Path, wanted: str | None, dest: Path) -> str:
    with zipfile.ZipFile(archive) as zf:
        members = [m for m in zf.namelist() if not m.endswith("/")]
        if len(members) > MAX_ZIP_MEMBERS:
            raise ValueError(f"el ZIP tiene demasiados ficheros ({len(members)})")
        total = sum(zf.getinfo(m).file_size for m in members)
        if total > MAX_ZIP_TOTAL:
            raise ValueError("el ZIP descomprime demasiado en total")
        if wanted:
            chosen = [m for m in members if m == wanted or m.rsplit("/", 1)[-1] == wanted]
        else:
            chosen = [m for m in members if m.lower().endswith(".elf")]
        if len(chosen) != 1:
            raise ValueError(f"el ZIP no tiene un único payload claro ({len(chosen)} candidatos)")
        info = zf.getinfo(chosen[0])
        if info.file_size > MAX_DOWNLOAD:
            raise ValueError("payload dentro del ZIP demasiado grande")
        if info.compress_size and info.file_size / info.compress_size > MAX_ZIP_RATIO:
            raise ValueError("el ZIP parece una zip bomb (ratio de compresión absurdo)")
        with zf.open(info) as src, open(dest, "wb") as out:
            shutil.copyfileobj(src, out)
        return chosen[0]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


# ─── sync ───────────────────────────────────────────────────────────


def target_name(slot: dict, version: str, ext: str) -> str:
    return f"{slot['id']}_{util.safe_part(version)}{ext}"


def sync_one(
    slot: dict,
    old: dict | None,
    http: Http,
    release,
    paths: Paths,
    publish: bool,
    duplicate_of: str | None = None,
) -> tuple[str, dict | None, str]:
    """Devuelve (estado, nuevo_registro, motivo). estado: unchanged|updated|planned|failed.

    `release` es la Release del mirror (ver `github`), o None en una simulación
    sin token. `duplicate_of` es el SHA-256 del binario que ya se publica en
    lugar de esta fuente (ver `published`): ese binario no se vuelve a subir."""
    rel = latest_release(http, slot["key"], bool(slot.get("include_prereleases")))
    assets = rel.get("assets") or []
    asset = pick_asset(assets, slot, (old or {}).get("source_asset"), (old or {}).get("version"))
    if not asset:
        raise LookupError(
            f"ningún fichero de la release {rel.get('tag_name')} encaja "
            f"({', '.join(a['name'] for a in assets) or 'sin ficheros'})"
        )
    version = release_version(rel)
    release_day = release_date(rel)
    source_url = asset["browser_download_url"]
    fingerprint = {
        "asset_id": asset.get("id"),
        "size": asset.get("size"),
        "updated_at": asset.get("updated_at"),
        "url": source_url,
    }
    if old and old.get("fingerprint") == fingerprint and old.get("version") == version:
        # Un duplicado no se publica, así que da igual que su fichero ya no esté en la Release.
        if release is None or duplicate_of or old.get("filename") in release.assets:
            return "unchanged", old, ""
    if not publish:
        return "planned", None, f"{(old or {}).get('version', '-')} -> {version} ({asset['name']})"

    workdir = paths.downloads / slot["id"]
    shutil.rmtree(workdir, ignore_errors=True)
    try:
        workdir.mkdir(parents=True)
        raw = workdir / "upstream.bin"
        size, digest = http.download(source_url, raw)
        expected = asset_digest(asset)
        if expected and expected != digest:
            raise ValueError("el SHA-256 descargado no coincide con el que publica el autor")
        if asset.get("size") and asset["size"] != size:
            raise ValueError("el tamaño descargado no coincide con el que publica el autor")
        is_zip = asset["name"].lower().endswith(".zip")
        if is_zip:
            payload = workdir / "payload"
            inner = extract_from_zip(raw, slot.get("extract_file"), payload)
            ext = Path(inner).suffix.lower() if Path(inner).suffix.lower() in PAYLOAD_EXTS else ".elf"
            checksum = sha256_file(payload)
            size = payload.stat().st_size
        else:
            payload = raw
            inner = None
            ext = Path(asset["name"]).suffix.lower()
            checksum = digest
        name = target_name(slot, version, ext)
        if checksum != duplicate_of:
            if name in release.assets and not release.has(name, size, checksum):
                # misma versión con contenido distinto (re-subida del autor): nombre nuevo
                name = target_name(slot, f"{version}_{checksum[:8]}", ext)
            if not release.has(name, size, checksum):
                release.upload(payload, name, checksum)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    record = {
        "id": slot["id"],
        "version": version,
        "filename": name,
        "checksum": checksum,
        "size": size,
        "last_update": release_day or util.now_utc().date().isoformat(),
        "source_asset": asset["name"],
        "source_direct": source_url,
        "fingerprint": fingerprint,
        "prerelease": bool(rel.get("prerelease")),
    }
    if inner:
        record["extract_file"] = inner
    return "updated", record, ""


def _sync_slot(
    slot: dict, state: dict, http: Http, release, paths: Paths, publish: bool, duplicate_of: str | None
) -> tuple[dict, str, dict | None, str, bool]:
    old = state.get(slot["id"])
    try:
        status, record, reason = sync_one(slot, old, http, release, paths, publish, duplicate_of)
        transient = False
    except Exception as err:  # noqa: BLE001 - un payload roto no para el resto
        status, record, reason = "failed", None, str(err)
        # 0 = sin respuesta (red caída, timeout)
        transient = isinstance(err, HttpError) and (err.rate_limited() or err.status in (0,) + RETRYABLE)
        util.log(f"::warning::{slot['id']}: {err}")
    return slot, status, record, reason, transient


def _update_failure_state(paths: Paths, catalog: dict, results: list[dict], issues) -> None:
    """Actualiza `sources/failure-state.json` tras un sync con publicación.

    - Un payload que funciona (o no cambia) borra su contador de fallos.
    - Los errores transitorios (rate limit, red, 5xx) no cuentan ni borran.
    - Tras `FAILURE_WARN_THRESHOLD` fallos seguidos se abre una issue, una sola
      vez por racha; si no se pudo abrir, se reintenta en la siguiente ejecución.

    Solo avisa: la fuente sigue activa y su última copia buena sigue publicada.
    """
    failures = util.read_json(paths.failure_state, {})
    copies = util.read_json(paths.state, {})
    by_id = {s["id"]: s for s in catalog["sources"]}
    now = util.now_utc().isoformat()
    for result in results:
        slot_id = result["id"]
        if result["status"] in ("updated", "unchanged"):
            failures.pop(slot_id, None)
            continue
        if result["status"] != "failed" or result.get("transient"):
            continue
        entry = failures.setdefault(slot_id, {"failures": 0, "warned": False})
        entry["failures"] += 1
        entry["last_failure"] = now
        entry["last_error"] = result["reason"]
    # Fuera las que ya no están en el catálogo o están excluidas a mano.
    active = {k for k, s in by_id.items() if s.get("status") == "active"}
    failures = {k: v for k, v in failures.items() if k in active}
    for slot_id, entry in sorted(failures.items()):
        if entry["failures"] < FAILURE_WARN_THRESHOLD or entry.get("warned"):
            continue
        slot = by_id[slot_id]
        safe_reason = util.cell(entry.get("last_error", ""), 300)
        kept = (
            "sigue publicada su última copia buena" if slot_id in copies else "todavía no tiene ninguna copia publicada"
        )
        entry["warned"] = issues.open(
            f"Payload con fallos repetidos: {slot_id}",
            f"El paso `sync` lleva {entry['failures']} fallos seguidos con este payload; {kept}.\n\n"
            f"| Payload | Repo | Último error |\n| --- | --- | --- |\n"
            f"| {slot_id} | {util.repo_url(slot['key'], slot.get('source'))} | {safe_reason} |\n\n"
            "El mirror no lo excluye ni lo borra. Si el repo ha desaparecido o ya no se quiere seguir, "
            "añádelo a `sources/manual/overrides.toml` con `skip = true`. "
            "Cuando vuelva a funcionar, el contador se pone a cero y una racha nueva abrirá otra issue.",
        )
    util.write_json(paths.failure_state, dict(sorted(failures.items())))


def _upload_missing(catalog, state, http, release, paths, active, duplicate_of, collect) -> None:
    """Nada se publica sin su fichero en la Release.

    Un duplicado cuyo fichero ya borró `prune` deja de serlo si la fuente que se
    quedaba cambia de binario (también con `--only` sobre ella): ahora se publica,
    así que se sube aquí, antes de que `build_outputs` lo ponga en payloads.json.
    Si no se puede, y no estaba ya publicado, se olvida su copia para que no se
    publique; la siguiente ejecución lo intenta de nuevo desde cero."""
    synced = {s["id"] for s in active}
    previous = util.read_json(paths.payloads, None)
    # Sin payloads.json anterior no se sabe qué estaba publicado: no se olvida nada.
    already = None if previous is None else {p.get("id") for p in previous.get("payloads", [])}
    seen: set[str] = set()
    while True:  # olvidar un duplicado puede hacer que se publique otro del mismo grupo
        pending = [
            s
            for s in published.select(catalog["sources"], state).slots
            if s["id"] not in seen and state[s["id"]]["filename"] not in release.assets
        ]
        if not pending:
            return
        for slot in pending:
            slot_id = slot["id"]
            seen.add(slot_id)
            if slot_id in duplicate_of or slot_id not in synced:
                collect(*_sync_slot(slot, state, http, release, paths, True, None))
                if state[slot_id]["filename"] in release.assets:
                    continue
            if already is None or slot_id in already:
                util.log(f"::error::{slot_id}: su fichero {state[slot_id]['filename']} no está en la Release")
            else:
                util.log(f"::warning::{slot_id}: no se publica hasta que se pueda subir su fichero")
                del state[slot_id]


def sync(paths: Paths, http: Http, publish: bool, only: str | None = None, release=None, issues=None) -> dict:
    """Actualiza `sources/state.json` y sube a la Release lo nuevo (con `publish`).
    `release` e `issues` son los adaptadores de `github`; por defecto, los de este repo.
    `payloads.json` lo escribe después `outputs.build_outputs`."""
    catalog = util.read_json(paths.catalog, None)
    if not catalog:
        raise SystemExit("falta sources/catalog.json: ejecuta antes `discover`")
    state = util.read_json(paths.state, {})
    if release is None and (publish or http.token):
        release = github.MirrorRelease(http)
    if release is not None:
        release.load(create=publish)
    issues = issues or github.Issues(http)
    duplicates = published.select(catalog["sources"], state).duplicates
    duplicate_of = {dup: state[kept]["checksum"] for dup, kept in duplicates.items()}
    counts = {"unchanged": 0, "updated": 0, "planned": 0, "failed": 0, "excluded": 0}
    by_id: dict[str, dict] = {}  # resultado de cada fuente
    active = []
    for slot in catalog["sources"]:
        if only and only not in (slot["id"], slot["key"], slot["name"]):
            continue
        if slot["status"] != "active":
            counts["excluded"] += 1
            by_id[slot["id"]] = {"id": slot["id"], "status": "excluded", "reason": slot.get("reason")}
            continue
        active.append(slot)

    def collect(slot, status, record, reason, transient):
        previous = by_id.get(slot["id"])
        if previous:
            counts[previous["status"]] -= 1
        counts[status] += 1
        if record is not None:
            state[slot["id"]] = record
        if status in ("updated", "planned"):
            util.log(f"{status}: {slot['id']} {reason}".rstrip())
        by_id[slot["id"]] = {"id": slot["id"], "status": status, "reason": reason, "transient": transient}

    # En paralelo: cada payload es I/O (API + descarga + subida) y su directorio
    # de trabajo es propio, así que no hay colisiones.
    with ThreadPoolExecutor(max_workers=SYNC_WORKERS) as pool:
        futures = [
            pool.submit(_sync_slot, slot, state, http, release, paths, publish, duplicate_of.get(slot["id"]))
            for slot in active
        ]
        for future in as_completed(futures):
            collect(*future.result())  # en el hilo principal: el estado no se toca desde los hilos
    if publish:
        _upload_missing(catalog, state, http, release, paths, active, duplicate_of, collect)
    results = sorted(by_id.values(), key=lambda r: r["id"])
    if publish:
        active_ids = {s["id"] for s in catalog["sources"] if s["status"] == "active"}
        state = {k: v for k, v in state.items() if k in active_ids}
        util.write_json(paths.state, dict(sorted(state.items())))
        _update_failure_state(paths, catalog, results, issues)
    http.save_cache()
    report = {
        "finished": util.now_utc().isoformat(),
        "publish": publish,
        "counts": counts,
        "api_calls": http.calls,
        "results": results,
    }
    util.write_json(paths.sync_report, report)
    util.log(f"sync: {json.dumps(counts)}; {http.calls} peticiones HTTP")
    return report
