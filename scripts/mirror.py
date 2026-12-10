#!/usr/bin/env python3
"""Mirror unificado de payloads PS5.

Pipeline (cada paso consume lo que deja el anterior):

    discover  catálogos de los repos de origen + sources/manual/ -> sources/catalog.json
    sync      sources/catalog.json + releases de cada autor -> Release propia,
              sources/state.json, payloads.json, SHA256SUMS
    render    payloads.json -> tabla del README.md
    prune     borra de la Release los ficheros que payloads.json ya no usa
    health    mirror-health.json

Solo usa la biblioteca estándar de Python 3.11+.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = os.environ.get("GITHUB_REPOSITORY", "dsancalm/ps5-payloads-mirror")
RELEASE_TAG = "payloads-mirror"
CATALOG_TITLE = "PS5 Payloads Mirror (dsancalm)"
ICONS_URL = "https://raw.githubusercontent.com/itsPLK/ps5-payloads-mirror/main/icons.json"
DEFAULT_CATEGORY = "Utilities & Tools"
PAYLOAD_EXTS = (".elf", ".bin")
MAX_DOWNLOAD = 512 * 1024 * 1024  # límite de descarga de Payload Manager
SHRINK_RATIO = 0.7  # un catálogo de origen que pierde más del 30 % se ignora
SHRINK_FLOOR = 10
HEALTH_REFRESH_DAYS = 7  # commit periódico: GitHub desactiva el cron tras 60 días sin actividad
USER_AGENT = "ps5-payloads-mirror (+https://github.com/" + REPO + ")"


def log(*parts) -> None:
    print(*parts, flush=True)


def now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


# ─── Rutas ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Paths:
    root: Path = ROOT

    @property
    def upstreams(self) -> Path:
        return self.root / "sources" / "upstreams.toml"

    @property
    def overrides(self) -> Path:
        return self.root / "sources" / "manual" / "overrides.toml"

    @property
    def additional(self) -> Path:
        return self.root / "sources" / "manual" / "additional.json"

    @property
    def snapshots(self) -> Path:
        return self.root / "sources" / "snapshots"

    @property
    def catalog(self) -> Path:
        return self.root / "sources" / "catalog.json"

    @property
    def state(self) -> Path:
        return self.root / "sources" / "state.json"

    @property
    def payloads(self) -> Path:
        return self.root / "payloads.json"

    @property
    def sums(self) -> Path:
        return self.root / "SHA256SUMS"

    @property
    def readme(self) -> Path:
        return self.root / "README.md"

    @property
    def health(self) -> Path:
        return self.root / "mirror-health.json"

    @property
    def stats(self) -> Path:
        return self.root / "download_stats.json"

    @property
    def cache(self) -> Path:
        return self.root / ".cache" / "http-cache.json"

    @property
    def reports(self) -> Path:
        return self.root / "reports"

    @property
    def downloads(self) -> Path:
        return self.root / ".cache" / "downloads"


def read_json(path: Path, default):
    try:
        with open(path, encoding="utf-8") as stream:
            return json.load(stream)
    except FileNotFoundError:
        return default


def write_json(path: Path, value) -> None:
    """Escritura atómica: o queda el fichero nuevo entero o el anterior."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def write_text(path: Path, text: str) -> bool:
    """Escribe solo si cambia; devuelve True si cambió."""
    old = path.read_text(encoding="utf-8") if path.exists() else None
    if old == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return True


# ─── Identidad de una fuente ────────────────────────────────────────

REPO_URL = re.compile(r"^https?://([^/\s]+)/([^/\s]+)/([^/\s#?]+)")


def source_key(url: str | None) -> str | None:
    """`https://GitHub.com/Owner/Repo/releases` -> `github.com/owner/repo`."""
    if not url:
        return None
    match = REPO_URL.match(url.strip())
    if not match:
        return None
    host, owner, repo = (part.lower() for part in match.groups())
    if repo.endswith(".git"):
        repo = repo[:-4]
    if host in {"api.github.com", "raw.githubusercontent.com", "codeload.github.com"}:
        return None
    return f"{host}/{owner}/{repo}"


def repo_url(key: str, display: str | None = None) -> str:
    """URL de navegador del repo; conserva mayúsculas si las conocemos."""
    if display and source_key(display) == key:
        match = REPO_URL.match(display.strip())
        host, owner, repo = match.groups()
        if repo.endswith(".git"):
            repo = repo[:-4]
        return f"https://{host.lower()}/{owner}/{repo}"
    return f"https://{key}"


def slug(text: str) -> str:
    out = re.sub(r"[^a-z0-9._]+", "-", (text or "").lower())
    out = re.sub(r"^[-._]+|[-._]+$", "", out)
    out = re.sub(r"\.{2,}", ".", out)
    return out[:127] or "payload"


def safe_part(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", text or "").strip("-.") or "0"


# ─── HTTP ───────────────────────────────────────────────────────────


class HttpError(Exception):
    def __init__(self, status: int, url: str, body: str = ""):
        super().__init__(f"HTTP {status} en {url}: {body[:200]}")
        self.status = status
        self.url = url


class Http:
    """Cliente mínimo con caché ETag para las APIs de releases."""

    def __init__(self, token: str | None = None, cache_path: Path | None = None, attempts: int = 3):
        self.token = token
        self.cache_path = cache_path
        self.cache = read_json(cache_path, {}) if cache_path else {}
        self.attempts = attempts
        self.calls = 0

    def save_cache(self) -> None:
        if self.cache_path:
            write_json(self.cache_path, self.cache)

    def _headers(self, url: str, extra: dict | None = None) -> dict:
        headers = {"User-Agent": USER_AGENT}
        host = urllib.parse.urlparse(url).hostname or ""
        if host in {"api.github.com", "uploads.github.com"}:
            headers["Accept"] = "application/vnd.github+json"
            headers["X-GitHub-Api-Version"] = "2022-11-28"
            if self.token:
                headers["Authorization"] = f"Bearer {self.token}"
        if extra:
            headers.update(extra)
        return headers

    def request(self, method: str, url: str, data: bytes | None = None,
                headers: dict | None = None, timeout: int = 60) -> tuple[int, dict, bytes]:
        last: Exception | None = None
        for attempt in range(1, self.attempts + 1):
            req = urllib.request.Request(url, data=data, method=method,
                                         headers=self._headers(url, headers))
            try:
                self.calls += 1
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    return resp.status, dict(resp.headers), resp.read()
            except urllib.error.HTTPError as err:
                body = err.read().decode("utf-8", "replace")
                if err.code == 304:
                    return 304, dict(err.headers), b""
                if err.code in (500, 502, 503, 504) and attempt < self.attempts:
                    last = HttpError(err.code, url, body)
                    time.sleep(2 * attempt)
                    continue
                raise HttpError(err.code, url, body) from None
            except (urllib.error.URLError, TimeoutError, ConnectionError) as err:
                last = err
                if attempt < self.attempts:
                    time.sleep(2 * attempt)
        raise HttpError(0, url, str(last))

    def get_json(self, url: str, use_cache: bool = True):
        cached = self.cache.get(url) if use_cache else None
        extra = {"If-None-Match": cached["etag"]} if cached and cached.get("etag") else None
        status, headers, body = self.request("GET", url, headers=extra)
        if status == 304 and cached:
            return cached["body"]
        value = json.loads(body.decode("utf-8"))
        etag = headers.get("ETag") or headers.get("Etag")
        if use_cache and etag:
            self.cache[url] = {"etag": etag, "body": value}
        return value

    def get_text(self, url: str) -> str:
        _, _, body = self.request("GET", url)
        return body.decode("utf-8")

    def download(self, url: str, dest: Path, limit: int = MAX_DOWNLOAD) -> tuple[int, str]:
        """Descarga a `dest` y devuelve (bytes, sha256). Sin token: las URLs de
        descarga redirigen a otro host y no deben recibir credenciales."""
        dest.parent.mkdir(parents=True, exist_ok=True)
        last: Exception | None = None
        for attempt in range(1, self.attempts + 1):
            try:
                return self._download_once(url, dest, limit)
            except urllib.error.HTTPError as err:
                last = HttpError(err.code, url, "descarga")
                if err.code < 500:
                    break
            except (urllib.error.URLError, TimeoutError, ConnectionError) as err:
                last = HttpError(0, url, f"descarga: {err}")
            if attempt < self.attempts:
                time.sleep(3 * attempt)
        raise last

    def _download_once(self, url: str, dest: Path, limit: int) -> tuple[int, str]:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        digest = hashlib.sha256()
        size = 0
        self.calls += 1
        with urllib.request.urlopen(req, timeout=300) as resp, open(dest, "wb") as out:
            while True:
                chunk = resp.read(1 << 16)
                if not chunk:
                    break
                size += len(chunk)
                if size > limit:
                    raise ValueError(f"descarga mayor de {limit} bytes")
                digest.update(chunk)
                out.write(chunk)
        return size, digest.hexdigest()


# ─── discover ───────────────────────────────────────────────────────

HINT_FIELDS = ("asset_pattern", "extract_file", "include_prereleases")
TEXT_FIELDS = ("name", "description", "category", "icon_key", "author")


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
        norm = source_key("https://" + key) if "://" not in key else source_key(key)
        if not norm:
            raise ValueError(f"overrides.toml: clave no válida {key!r}")
        out[norm] = value
    return out


def asset_name_from_url(url: str | None) -> str | None:
    if not url or "/releases/download/" not in url:
        return None
    return urllib.parse.unquote(url.rsplit("/", 1)[-1])


def normalize_upstream(document, upstream: dict) -> list[dict]:
    """Convierte el catálogo de un repo de origen a entradas comparables."""
    items = document.get("payloads", []) if isinstance(document, dict) else document
    out = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        key = source_key(item.get("source")) or source_key(item.get("source_direct"))
        if not key:
            continue
        upstream_asset = asset_name_from_url(item.get("source_direct"))
        url = item.get("url") or ""
        if not upstream_asset and source_key(url) == key:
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
        out.append({k: v for k, v in entry.items() if v not in (None, "")})
    out.sort(key=lambda e: e["key"])
    return out


def apply_hint_file(entries: list[dict], hints: dict) -> None:
    """Correcciones tipo atlas (`manual.toml`): asset_pattern, track_prerelease, skip."""
    by_key = {e["key"]: e for e in entries}
    for url, value in hints.items():
        key = source_key(url)
        if not key or key not in by_key or not isinstance(value, dict):
            continue
        entry = by_key[key]
        if value.get("asset_pattern"):
            entry["asset_pattern"] = value["asset_pattern"]
        if value.get("track_prerelease"):
            entry["include_prereleases"] = True


def fetch_upstream(http: Http, upstream: dict, paths: Paths, report: list) -> list[dict]:
    name = upstream["name"]
    snapshot_path = paths.snapshots / f"{name}.json"
    previous = read_json(snapshot_path, None)
    try:
        document = http.get_json(upstream["catalog"], use_cache=False)
        entries = normalize_upstream(document, upstream)
    except Exception as err:  # noqa: BLE001 - un origen caído no para el resto
        log(f"::warning::{name}: no se pudo leer el catálogo ({err}); uso la copia anterior")
        report.append({"upstream": name, "status": "error", "reason": str(err)})
        return previous["entries"] if previous else []
    if previous and len(previous["entries"]) >= SHRINK_FLOOR \
            and len(entries) < len(previous["entries"]) * SHRINK_RATIO:
        log(f"::warning::{name}: el catálogo bajó de {len(previous['entries'])} a {len(entries)} "
            "entradas; lo ignoro y uso la copia anterior")
        report.append({"upstream": name, "status": "shrunk", "count": len(entries)})
        return previous["entries"]
    if upstream.get("hints"):
        try:
            apply_hint_file(entries, tomllib.loads(http.get_text(upstream["hints"])))
        except Exception as err:  # noqa: BLE001 - sin pistas se sigue con el catálogo
            log(f"::warning::{name}: no se pudieron leer sus correcciones ({err})")
            if previous:
                old = {e["key"]: e for e in previous["entries"]}
                for entry in entries:
                    for fld in ("asset_pattern", "include_prereleases"):
                        if fld in old.get(entry["key"], {}) and fld not in entry:
                            entry[fld] = old[entry["key"]][fld]
    write_json(snapshot_path, {"upstream": name, "catalog": upstream["catalog"],
                               "count": len(entries), "entries": entries})
    report.append({"upstream": name, "status": "ok", "count": len(entries)})
    return entries


def merge(layers: list[tuple[str, list[dict]]], overrides: dict[str, dict],
          previous: dict[str, dict]) -> dict[str, dict]:
    """Une las capas por `host/owner/repo`. El orden de `layers` es la prioridad."""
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
                slot["hints"].append({"asset": entry["asset_hint"],
                                      "version": entry.get("version_hint")})
    # Las fuentes que ya teníamos no se pierden aunque desaparezcan de los orígenes.
    for key, old in previous.items():
        if key not in merged:
            slot = {k: v for k, v in old.items() if k not in ("status", "reason", "new")}
            slot["seen_in"] = []
            merged[key] = slot
    for key, override in overrides.items():
        slot = merged.setdefault(key, {"key": key, "seen_in": ["manual"], "hints": []})
        for fld, value in override.items():
            if fld in ("skip", "reason"):
                continue
            slot[fld] = value
        if override.get("skip"):
            slot["status"] = "excluded"
            slot["reason"] = override.get("reason", "excluido a mano")
    for slot in merged.values():
        slot.setdefault("status", "active")
        if not slot.get("name"):
            slot["name"] = slot["key"].rsplit("/", 1)[-1]
        slot["source"] = repo_url(slot["key"], slot.get("source")) + "/releases"
        slot.setdefault("category", DEFAULT_CATEGORY)
        slot.setdefault("author", slot["key"].split("/")[1])
    assign_ids(merged, previous)
    return dict(sorted(merged.items()))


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
        wanted = slug(slot.get("id") or slot.get("upstream_id") or slot["name"])
        candidate = wanted
        if candidate in taken:
            candidate = slug(f"{wanted}-{slot['key'].split('/')[1]}")
        n = 2
        while candidate in taken:
            candidate = f"{wanted}-{n}"
            n += 1
        slot["id"] = candidate
        taken.add(candidate)


def discover(paths: Paths, http: Http, open_issue: bool = False) -> dict:
    upstreams = load_upstreams(paths)
    overrides = load_overrides(paths)
    previous_doc = read_json(paths.catalog, None)
    previous = {s["key"]: s for s in previous_doc["sources"]} if previous_doc else {}
    report: list[dict] = []
    layers = []
    for upstream in sorted(upstreams, key=lambda u: u.get("priority", 99)):
        layers.append((upstream["label"], fetch_upstream(http, upstream, paths, report)))
    additional = read_json(paths.additional, [])
    layers.append(("manual", [{"key": k, "source": u} for u in additional
                              if (k := source_key(u))]))
    merged = merge(layers, overrides, previous)
    new = []
    if previous_doc is not None:
        for key, slot in merged.items():
            if key not in previous:
                slot["new"] = True
                new.append(slot)
    document = {
        "generated": now_utc().isoformat(),
        "upstreams": report,
        "counts": {
            "total": len(merged),
            "active": sum(1 for s in merged.values() if s["status"] == "active"),
            "excluded": sum(1 for s in merged.values() if s["status"] == "excluded"),
        },
        "sources": [{k: v for k, v in s.items() if k != "new"} for s in merged.values()],
    }
    write_json(paths.catalog, document)
    log(f"discover: {document['counts']['total']} fuentes "
        f"({document['counts']['active']} activas, {document['counts']['excluded']} excluidas), "
        f"{len(new)} nuevas")
    if new and open_issue:
        create_new_sources_issue(http, new)
    return {"new": [s["key"] for s in new], **document["counts"]}


def create_new_sources_issue(http: Http, new: list[dict]) -> None:
    lines = ["El paso `discover` ha encontrado fuentes que no estaban en el catálogo.",
             "Las activas se descargan y publican en esta misma ejecución; las excluidas solo se registran.",
             "",
             "| Payload | Repo | Visto en | Estado |",
             "| --- | --- | --- | --- |"]
    for slot in new:
        lines.append(f"| {cell(slot['name'])} | {repo_url(slot['key'], slot.get('source'))} | "
                     f"{', '.join(slot['seen_in'])} | {slot['status']} |")
    lines += ["", "Para excluir uno, añádelo a `sources/manual/overrides.toml` con `skip = true`."]
    title = f"Nuevos payloads detectados ({len(new)})"
    try:
        http.request("POST", f"https://api.github.com/repos/{REPO}/issues",
                     data=json.dumps({"title": title, "body": "\n".join(lines)}).encode(),
                     headers={"Content-Type": "application/json"})
        log(f"issue creada: {title}")
    except HttpError as err:
        log(f"::warning::no se pudo crear la issue: {err}")


# ─── releases de origen ─────────────────────────────────────────────


def api_base(key: str) -> tuple[str, str]:
    host, owner, repo = key.split("/")
    if host == "github.com":
        return "github", f"https://api.github.com/repos/{owner}/{repo}"
    return "gitea", f"https://{host}/api/v1/repos/{owner}/{repo}"


def latest_release(http: Http, key: str, include_prereleases: bool) -> dict:
    """La release más reciente publicada. Se lee la lista (la más nueva primero)
    y no el endpoint `latest`, que algunos Forgejo no tienen y que en GitHub
    puede apuntar a una release antigua marcada a mano."""
    kind, base = api_base(key)
    url = f"{base}/releases?per_page=10" if kind == "github" else f"{base}/releases?limit=10"
    releases = http.get_json(url)
    if not isinstance(releases, list):
        raise LookupError("respuesta inesperada de la API de releases")
    published = [r for r in releases if isinstance(r, dict) and not r.get("draft")]
    for release in published:
        if include_prereleases or not release.get("prerelease"):
            return release
    if published:
        raise LookupError("solo hay pre-releases (añade include_prereleases si se quieren)")
    raise LookupError("no hay releases publicadas")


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
        if len(word) > 2 and word not in {"ps5", "ps4", "com", "github", "payload", "release", "releases"} \
                and word in low:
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


def pick_asset(assets: list[dict], slot: dict, previous_asset: str | None = None,
               previous_version: str | None = None) -> dict | None:
    names = {a["name"]: a for a in assets}
    usable = [a for a in assets if is_payload_name(a["name"]) or a["name"].lower().endswith(".zip")]
    pattern = slot.get("asset_pattern")
    if pattern:
        rx = re.compile(pattern, re.I)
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


def asset_digest(asset: dict) -> str | None:
    digest = asset.get("digest") or ""
    return digest[7:].lower() if digest.startswith("sha256:") else None


def extract_from_zip(archive: Path, wanted: str | None, dest: Path) -> str:
    with zipfile.ZipFile(archive) as zf:
        members = [m for m in zf.namelist() if not m.endswith("/")]
        if wanted:
            chosen = [m for m in members if m == wanted or m.rsplit("/", 1)[-1] == wanted]
        else:
            chosen = [m for m in members if m.lower().endswith(".elf")]
        if len(chosen) != 1:
            raise ValueError(f"el ZIP no tiene un único payload claro ({len(chosen)} candidatos)")
        info = zf.getinfo(chosen[0])
        if info.file_size > MAX_DOWNLOAD:
            raise ValueError("payload dentro del ZIP demasiado grande")
        with zf.open(info) as src, open(dest, "wb") as out:
            shutil.copyfileobj(src, out)
        return chosen[0]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


# ─── Release propia ─────────────────────────────────────────────────


class MirrorRelease:
    def __init__(self, http: Http, repo: str = REPO, tag: str = RELEASE_TAG):
        self.http = http
        self.repo = repo
        self.tag = tag
        self.release: dict | None = None
        self.assets: dict[str, dict] = {}

    @property
    def api(self) -> str:
        return f"https://api.github.com/repos/{self.repo}"

    def download_url(self, name: str) -> str:
        return f"https://github.com/{self.repo}/releases/download/{self.tag}/{urllib.parse.quote(name)}"

    def load(self, create: bool = False) -> None:
        try:
            self.release = self.http.get_json(f"{self.api}/releases/tags/{self.tag}", use_cache=False)
        except HttpError as err:
            if err.status != 404:
                raise
            if not create:
                self.release = None
                self.assets = {}
                return
            body = {"tag_name": self.tag, "name": "Payloads Mirror", "target_commitish": "main",
                    "body": "Binarios publicados automáticamente. El catálogo es `payloads.json`."}
            _, _, raw = self.http.request("POST", f"{self.api}/releases", data=json.dumps(body).encode(),
                                          headers={"Content-Type": "application/json"})
            self.release = json.loads(raw)
        self.assets = {}
        page = 1
        while self.release:
            batch = self.http.get_json(
                f"{self.api}/releases/{self.release['id']}/assets?per_page=100&page={page}", use_cache=False)
            for asset in batch:
                self.assets[asset["name"]] = asset
            if len(batch) < 100:
                break
            page += 1

    def has(self, name: str, size: int, checksum: str) -> bool:
        asset = self.assets.get(name)
        if not asset or asset.get("size") != size or asset.get("state", "uploaded") != "uploaded":
            return False
        remote = asset_digest(asset)
        return remote is None or remote == checksum

    def upload(self, path: Path, name: str, checksum: str) -> dict:
        url = (f"https://uploads.github.com/repos/{self.repo}/releases/{self.release['id']}/assets"
               f"?name={urllib.parse.quote(name)}")
        data = path.read_bytes()
        _, _, raw = self.http.request("POST", url, data=data, timeout=600,
                                      headers={"Content-Type": "application/octet-stream"})
        asset = json.loads(raw)
        if asset.get("name") != name or asset.get("size") != len(data):
            raise ValueError(f"la subida de {name} no coincide en nombre o tamaño")
        remote = asset_digest(asset)
        if remote and remote != checksum:
            raise ValueError(f"la subida de {name} no coincide en SHA-256")
        self.assets[name] = asset
        return asset

    def delete(self, asset: dict) -> None:
        self.http.request("DELETE", f"{self.api}/releases/assets/{asset['id']}")
        self.assets.pop(asset["name"], None)


# ─── sync ───────────────────────────────────────────────────────────


def target_name(slot: dict, version: str, ext: str) -> str:
    return f"{slot['id']}_{safe_part(version)}{ext}"


def sync_one(slot: dict, old: dict | None, http: Http, release: MirrorRelease | None,
             paths: Paths, publish: bool) -> tuple[str, dict | None, str]:
    """Devuelve (estado, nuevo_registro, motivo). estado: unchanged|updated|planned|failed."""
    rel = latest_release(http, slot["key"], bool(slot.get("include_prereleases")))
    assets = rel.get("assets") or []
    asset = pick_asset(assets, slot, (old or {}).get("source_asset"), (old or {}).get("version"))
    if not asset:
        raise LookupError(f"ningún fichero de la release {rel.get('tag_name')} encaja "
                          f"({', '.join(a['name'] for a in assets) or 'sin ficheros'})")
    version = rel.get("tag_name") or rel.get("name") or "0"
    published = (rel.get("published_at") or rel.get("created_at") or "")[:10]
    source_url = asset["browser_download_url"]
    fingerprint = {"asset_id": asset.get("id"), "size": asset.get("size"),
                   "updated_at": asset.get("updated_at"), "url": source_url}
    if old and old.get("fingerprint") == fingerprint and old.get("version") == version:
        mirrored = old.get("filename")
        if release is None or (mirrored in release.assets):
            return "unchanged", old, ""
    if not publish:
        return "planned", None, f"{(old or {}).get('version', '-')} -> {version} ({asset['name']})"

    workdir = paths.downloads / slot["id"]
    shutil.rmtree(workdir, ignore_errors=True)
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
    if name in release.assets and not release.has(name, size, checksum):
        # misma versión con contenido distinto (re-subida del autor): nombre nuevo
        name = target_name(slot, f"{version}_{checksum[:8]}", ext)
    if not release.has(name, size, checksum):
        release.upload(payload, name, checksum)
    shutil.rmtree(workdir, ignore_errors=True)
    record = {
        "id": slot["id"], "version": version, "filename": name, "checksum": checksum, "size": size,
        "last_update": published or now_utc().date().isoformat(),
        "source_asset": asset["name"], "source_direct": source_url, "fingerprint": fingerprint,
        "prerelease": bool(rel.get("prerelease")),
    }
    if inner:
        record["extract_file"] = inner
    return "updated", record, ""


def sync(paths: Paths, http: Http, publish: bool, only: str | None = None) -> dict:
    catalog = read_json(paths.catalog, None)
    if not catalog:
        raise SystemExit("falta sources/catalog.json: ejecuta antes `discover`")
    state = read_json(paths.state, {})
    release = None
    if publish:
        release = MirrorRelease(http)
        release.load(create=True)
    elif http.token:
        release = MirrorRelease(http)
        release.load(create=False)
    results = []
    counts = {"unchanged": 0, "updated": 0, "planned": 0, "failed": 0, "excluded": 0}
    for slot in catalog["sources"]:
        if only and only not in (slot["id"], slot["key"], slot["name"]):
            continue
        if slot["status"] != "active":
            counts["excluded"] += 1
            results.append({"id": slot["id"], "status": "excluded", "reason": slot.get("reason")})
            continue
        old = state.get(slot["id"])
        try:
            status, record, reason = sync_one(slot, old, http, release, paths, publish)
        except Exception as err:  # noqa: BLE001 - un payload roto no para el resto
            status, record, reason = "failed", None, str(err)
            log(f"::warning::{slot['id']}: {err}")
        counts[status] += 1
        if record is not None:
            state[slot["id"]] = record
        if status in ("updated", "planned"):
            log(f"{status}: {slot['id']} {reason}".rstrip())
        results.append({"id": slot["id"], "status": status, "reason": reason})
    if publish:
        active_ids = {s["id"] for s in catalog["sources"] if s["status"] == "active"}
        state = {k: v for k, v in state.items() if k in active_ids}
        write_json(paths.state, dict(sorted(state.items())))
    http.save_cache()
    report = {"finished": now_utc().isoformat(), "publish": publish, "counts": counts,
              "api_calls": http.calls, "results": results}
    write_json(paths.reports / "sync-report.json", report)
    log(f"sync: {json.dumps(counts)}; {http.calls} peticiones HTTP")
    if publish:
        build_outputs(paths)
    return report


# ─── salidas ────────────────────────────────────────────────────────


def build_outputs(paths: Paths) -> dict:
    catalog = read_json(paths.catalog, {"sources": []})
    state = read_json(paths.state, {})
    items = []
    for slot in catalog["sources"]:
        record = state.get(slot["id"])
        if slot["status"] != "active" or not record:
            continue
        item = {
            "id": slot["id"],
            "name": slot["name"],
            "filename": record["filename"],
            "url": MirrorRelease(None).download_url(record["filename"]),
            "source": slot["source"],
            "source_direct": record["source_direct"],
            "description": slot.get("description", ""),
            "version": record["version"],
            "last_update": record["last_update"],
            "category": slot.get("category", DEFAULT_CATEGORY),
            "checksum": record["checksum"],
            "author": slot.get("author", ""),
        }
        if slot.get("icon_key"):
            item["icon_key"] = slot["icon_key"]
        items.append(item)
    items.sort(key=lambda i: (i["last_update"], i["name"].lower()), reverse=True)
    document = {"name": CATALOG_TITLE, "icons_url": ICONS_URL, "payloads": items}
    write_json(paths.payloads, document)
    write_text(paths.sums, "".join(f"{i['checksum']}  {i['filename']}\n"
                                   for i in sorted(items, key=lambda i: i["filename"])))
    return document


SEEN_LABELS = {"original": "original", "yanlong": "yanlong1989", "atlas": "atlas", "manual": "manual"}


def cell(text: str | None, limit: int = 140) -> str:
    text = re.sub(r"\s+", " ", text or "").strip().replace("|", "\\|")
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def payload_table(items: list[dict], seen_by_id: dict[str, list[str]]) -> str:
    rows = ["| Payload | Versión | Descripción | Actualizado | Visto en | Fuente | Descarga |",
            "| --- | --- | --- | --- | --- | --- | --- |"]
    for item in items:
        seen = ", ".join(SEEN_LABELS.get(s, s) for s in seen_by_id.get(item["id"], [])) or "—"
        rows.append(f"| **{cell(item['name'], 60)}** | `{cell(item['version'], 40)}` | "
                    f"{cell(item.get('description')) or '—'} | `{item['last_update']}` | {seen} | "
                    f"[Fuente]({item['source']}) | [Descargar]({item['url']}) |")
    return "\n".join(rows)


def replace_block(content: str, start: str, end: str, body: str) -> str:
    pattern = re.compile(re.escape(start) + r".*?" + re.escape(end), re.S)
    if not pattern.search(content):
        return content.rstrip("\n") + f"\n\n{start}\n{body}\n{end}\n"
    return pattern.sub(lambda _: f"{start}\n{body}\n{end}", content, count=1)


def render(paths: Paths) -> bool:
    document = read_json(paths.payloads, {"payloads": []})
    catalog = read_json(paths.catalog, {"counts": {}, "sources": []})
    seen_by_id = {s["id"]: s.get("seen_in", []) for s in catalog.get("sources", [])}
    items = document["payloads"]
    counts = catalog.get("counts", {})
    categories: dict[str, int] = {}
    for item in items:
        categories[item["category"]] = categories.get(item["category"], 0) + 1
    stats = (f"**{len(items)} payloads publicados** de {counts.get('active', len(items))} fuentes activas "
             f"({counts.get('excluded', 0)} excluidas). Categorías: "
             + ", ".join(f"{k} {v}" for k, v in sorted(categories.items(), key=lambda kv: -kv[1])) + ".")
    content = paths.readme.read_text(encoding="utf-8") if paths.readme.exists() else "# PS5 Payloads Mirror\n"
    content = replace_block(content, "<!-- STATS_START -->", "<!-- STATS_END -->", stats)
    content = replace_block(content, "<!-- PAYLOADS_START -->", "<!-- PAYLOADS_END -->", payload_table(items, seen_by_id))
    changed = write_text(paths.readme, content)
    log("render: README " + ("actualizado" if changed else "sin cambios"))
    return changed


# ─── prune ──────────────────────────────────────────────────────────


def prune(paths: Paths, http: Http, apply: bool) -> list[str]:
    """Borra de la Release los ficheros que `payloads.json` ya no usa.
    Debe ejecutarse después de publicar el commit del catálogo."""
    document = read_json(paths.payloads, {"payloads": []})
    wanted = {item["filename"] for item in document["payloads"]}
    if not wanted:
        log("prune: catálogo vacío; no borro nada")
        return []
    release = MirrorRelease(http)
    release.load(create=False)
    if not release.release:
        return []
    stats = read_json(paths.stats, {})
    removed = []
    for name, asset in sorted(release.assets.items()):
        if name in wanted:
            continue
        removed.append(name)
        if apply:
            stats[name] = {"download_count": asset.get("download_count", 0),
                           "deleted_at": now_utc().date().isoformat()}
            release.delete(asset)
    if apply and removed:
        write_json(paths.stats, dict(sorted(stats.items())))
    log(f"prune: {len(removed)} ficheros obsoletos" + ("" if apply else " (simulación)"))
    return removed


# ─── health ─────────────────────────────────────────────────────────


def health(paths: Paths) -> bool:
    report = read_json(paths.reports / "sync-report.json", None)
    if not report or not report.get("publish"):
        return False
    catalog = read_json(paths.catalog, {"counts": {}})
    payloads = read_json(paths.payloads, {"payloads": []})
    old = read_json(paths.health, {})
    value = {
        "repository": REPO,
        "last_check": report["finished"],
        "sources_total": catalog["counts"].get("total"),
        "sources_excluded": catalog["counts"].get("excluded"),
        "payloads_published": len(payloads["payloads"]),
        "failed_last_run": report["counts"].get("failed", 0),
        "failures": [{"id": r["id"], "reason": r["reason"]}
                     for r in report["results"] if r["status"] == "failed"],
    }
    same = {k: v for k, v in old.items() if k != "last_check"} == \
        {k: v for k, v in value.items() if k != "last_check"}
    if same and old.get("last_check"):
        age = now_utc() - datetime.fromisoformat(old["last_check"])
        if age.days < HEALTH_REFRESH_DAYS:
            return False
    write_json(paths.health, value)
    return True


# ─── CLI ────────────────────────────────────────────────────────────


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("discover", help="une los catálogos de origen en sources/catalog.json")
    p.add_argument("--issues", action="store_true", help="abre una issue con las fuentes nuevas")
    p = sub.add_parser("sync", help="descarga, verifica y publica")
    p.add_argument("--publish", action="store_true", help="sube a la Release y actualiza payloads.json")
    p.add_argument("--only", help="un solo payload (id, nombre o host/owner/repo)")
    sub.add_parser("render", help="regenera la tabla del README")
    p = sub.add_parser("prune", help="borra de la Release lo que el catálogo ya no usa")
    p.add_argument("--apply", action="store_true", help="borra de verdad (por defecto solo lista)")
    sub.add_parser("health", help="actualiza mirror-health.json")
    args = parser.parse_args(argv)

    paths = Paths()
    http = Http(os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN"), paths.cache)
    if args.command == "discover":
        discover(paths, http, open_issue=args.issues)
        http.save_cache()
    elif args.command == "sync":
        report = sync(paths, http, publish=args.publish, only=args.only)
        if report["counts"]["failed"] and args.only:
            return 1
    elif args.command == "render":
        render(paths)
    elif args.command == "prune":
        prune(paths, http, apply=args.apply)
    elif args.command == "health":
        health(paths)
    return 0


if __name__ == "__main__":
    sys.exit(main())
