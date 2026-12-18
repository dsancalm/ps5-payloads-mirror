"""Paso `icons`: construye `icons.json`, el catálogo de iconos de Payload Manager.

Formato de Payload Manager (CUSTOM_REPOSITORIES.md, «Payload Icons», en
itsPLK/ps5-payload-manager): icons.json = {"icons": {clave: data URI}} con
PNG, JPEG o SVG en base64 de 12 288 caracteres como mucho, sin WebP, unos 128x128.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import html
import io
import os
import re
import subprocess
import tempfile
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from . import util
from .discover import load_upstreams
from .http import Http
from .paths import DEFAULT_CATEGORY, Paths

ICON_PREFIXES = ("data:image/png;base64,", "data:image/jpeg;base64,", "data:image/svg+xml;base64,")
ICON_MAX_CHARS = 12288
ICON_SIZES = (128, 96, 64)
ICON_MIN_SIDE = 64  # en la búsqueda automática: menos es un favicon, no un icono
ICON_MAX_SIDE = 4096  # un logo mayor que esto es una foto o algo peor; no se descomprime
ICON_MAX_SOURCE = 5 * 1024 * 1024
GIT_TIMEOUT = 45  # un repo congelado no debe ocupar el workflow entero
ICON_RECHECK_DAYS = 7  # cada cuánto se vuelve a mirar el repo de un payload
ICON_MAX_TRIES = 3  # candidatos por repo que se llegan a descargar
ICON_EXTS = ("png", "jpg", "jpeg", "svg", "webp", "gif")
ICON_EXT_BONUS = {"png": 6, "jpg": 4, "jpeg": 4, "svg": 3}
# Carpetas de código ajeno o de recursos de interfaz: sus imágenes no son el logo del payload.
ICON_SKIP_DIRS = {
    "node_modules",
    "external",
    "extern",
    "third_party",
    "thirdparty",
    "3rdparty",
    "vendor",
    "deps",
    "samples",
    "sample",
    "examples",
    "example",
    "test",
    "tests",
    "icons",
    "flags",
    "fonts",
    "emoji",
}
ICON_SKIP_WORDS = re.compile(
    r"banner|screen|demo|social|thumb|preview|splash|background|wallpaper|button|btn|"
    r"wordmark|badge|donat|sponsor|kofi|paypal|github|discord|twitter|youtube|flag|"
    r"header|qr"
)
SVG_UNSAFE = re.compile(
    r"<(?:script|foreignObject)\b|\bon[a-z]+\s*=|javascript:|<!\s*(?:doctype|entity)|"
    # `data:` solo se admite para una imagen raster incrustada (logos exportados así);
    # `url(...)` solo para referencias internas (`url(#g)`, `url('#g')`).
    r"""(?:href|xlink:href)\s*=\s*["']\s*(?:https?:|//|data:(?!image/(?:png|jpe?g|gif|webp)[;,]))|"""
    r"""url\((?!\s*["']?\s*#)|@import|<\?xml-stylesheet""",
    re.I,
)
ICON_NAME = re.compile(r"(app[-_]?)?(icon|logo)([-_]?([0-9x@]+|mark|icon|square|nobg|color))?")


def svg_is_safe(text: str) -> bool:
    """Rechaza SVG con scripts, eventos o referencias externas; también con entidades HTML."""
    return not (SVG_UNSAFE.search(text) or SVG_UNSAFE.search(html.unescape(text)))


def valid_icon(data) -> bool:
    """Acepta solo data URIs que Payload Manager puede mostrar y que son inofensivos:
    base64 de verdad, PNG/JPEG con su cabecera o un SVG sin contenido activo."""
    if not isinstance(data, str) or not data.startswith(ICON_PREFIXES) or len(data) > ICON_MAX_CHARS:
        return False
    prefix = next(p for p in ICON_PREFIXES if data.startswith(p))
    try:
        raw = base64.b64decode(data[len(prefix) :], validate=True)
    except (binascii.Error, ValueError):
        return False
    if prefix == ICON_PREFIXES[0]:
        return raw.startswith(b"\x89PNG\r\n\x1a\n")
    if prefix == ICON_PREFIXES[1]:
        return raw.startswith(b"\xff\xd8\xff")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return "<svg" in text.lower() and svg_is_safe(text)


def icon_key(data: str) -> str:
    """Misma clave que el original: SHA-256 del data URI. Una imagen igual comparte entrada."""
    return hashlib.sha256(data.encode("ascii")).hexdigest()


def raw_image_url(url: str) -> str:
    """Las URLs `blob` de GitHub y `src` de Gitea/Forgejo son la página, no la imagen."""
    match = re.match(r"^https://github\.com/([^/]+)/([^/]+)/blob/(.+)$", url)
    if match:
        return f"https://raw.githubusercontent.com/{match[1]}/{match[2]}/{match[3]}"
    match = re.match(r"^(https://[^/]+/[^/]+/[^/]+)/src/(.+)$", url)
    if match:
        return f"{match[1]}/raw/{match[2]}"
    return url


def svg_ratio(text: str) -> float | None:
    match = re.search(r'viewBox\s*=\s*["\']\s*[-\d.]+[\s,]+[-\d.]+[\s,]+([\d.]+)[\s,]+([\d.]+)', text)
    if match:
        try:
            width, height = float(match[1]), float(match[2])
        except ValueError:
            return None
    else:
        width_match = re.search(r"""\bwidth\s*=\s*["']([\d.]+)(?:px)?["']""", text, re.I)
        height_match = re.search(r"""\bheight\s*=\s*["']([\d.]+)(?:px)?["']""", text, re.I)
        if not width_match or not height_match:
            return None
        try:
            width, height = float(width_match[1]), float(height_match[1])
        except ValueError:
            return None
    if width <= 0 or height <= 0:
        return None
    return max(width, height) / min(width, height)


def image_to_icon(raw: bytes, strict: bool = False) -> str:
    """Convierte una imagen en un data URI que Payload Manager acepta. Con `strict`
    (búsqueda automática) rechaza banners y miniaturas: un icono es casi cuadrado."""
    if raw.lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"<") and b"<svg" in raw[:4096]:
        text = raw.decode("utf-8")
        if not svg_is_safe(text):
            raise ValueError("SVG con scripts, eventos o referencias externas")
        text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
        text = re.sub(r">\s+<", "><", text).strip()
        ratio = svg_ratio(text)
        if strict and ratio is None:
            raise ValueError("SVG sin proporciones para confirmar que parece un icono")
        if strict and ratio > 2:
            raise ValueError(f"SVG no cuadrado (proporción {ratio:.1f})")
        data = "data:image/svg+xml;base64," + base64.b64encode(text.encode("utf-8")).decode("ascii")
        if len(data) > ICON_MAX_CHARS:
            raise ValueError(f"SVG de {len(data)} caracteres (máximo {ICON_MAX_CHARS})")
        return data

    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(raw)) as opened:
        width, height = opened.size
        if max(width, height) > ICON_MAX_SIDE:
            raise ValueError(f"imagen de {width}x{height}: demasiado grande para un icono")
        img = ImageOps.exif_transpose(opened)
        if strict and (min(width, height) < ICON_MIN_SIDE or max(width, height) > 2 * min(width, height)):
            raise ValueError(f"imagen de {width}x{height}: no parece un icono")
        alpha = img.mode in ("RGBA", "LA", "PA") or "transparency" in img.info
        img = img.convert("RGBA" if alpha else "RGB")
        if alpha and img.getchannel("A").getextrema()[0] >= 250:
            img, alpha = img.convert("RGB"), False
    for size in ICON_SIZES:
        small = img.copy()
        small.thumbnail((size, size), Image.Resampling.LANCZOS)
        encodings = [("png", small), ("png", small.quantize(128, method=Image.Quantize.FASTOCTREE))]
        if not alpha:
            encodings.append(("jpeg", small))
        for fmt, picture in encodings:
            buf = io.BytesIO()
            picture.save(buf, format=fmt.upper(), optimize=True, **({"quality": 85} if fmt == "jpeg" else {}))
            data = f"data:image/{fmt};base64," + base64.b64encode(buf.getvalue()).decode("ascii")
            if len(data) <= ICON_MAX_CHARS:
                return data
    raise ValueError(f"no cabe en {ICON_MAX_CHARS} caracteres ni a {ICON_SIZES[-1]} px")


# Glifos de Lucide (https://lucide.dev, lucide-static 1.93.0, licencia ISC: ver
# THIRD_PARTY_NOTICES.md), copiados tal cual: rejilla de 24x24 y trazo 2.
# Cada categoría: (color de fondo, nombre del icono en Lucide, contenido del <svg>).
_CATEGORY_ART = {
    "Utilities & Tools": (
        "#d97706",
        "wrench",
        '<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.106-3.105c.32-.322.863-.22.983.218a6 6 0 0 1-8.259 7.057l-7.91 7.91a1 1 0 0 1-2.999-3l7.91-7.91a6 6 0 0 1 7.057-8.259c.438.12.54.662.219.984z"/>',
    ),
    "System & Jailbreak": (
        "#dc2626",
        "lock-keyhole-open",
        '<circle cx="12" cy="16" r="1"/><rect width="18" height="12" x="3" y="10" rx="2"/><path d="M7 10V7a5 5 0 0 1 9.33-2.5"/>',
    ),
    "Graphics & Performance": (
        "#7c3aed",
        "gauge",
        '<path d="m12 14 4-4"/><path d="M3.34 19a10 10 0 1 1 17.32 0"/>',
    ),
    "Files & Saves": (
        "#2563eb",
        "folder-open",
        '<path d="m6 14 1.5-2.9A2 2 0 0 1 9.24 10H20a2 2 0 0 1 1.94 2.5l-1.54 6a2 2 0 0 1-1.95 1.5H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h3.9a2 2 0 0 1 1.69.9l.81 1.2a2 2 0 0 0 1.67.9H18a2 2 0 0 1 2 2v2"/>',
    ),
    "Networking & Servers": (
        "#059669",
        "network",
        '<rect x="16" y="16" width="6" height="6" rx="1"/><rect x="2" y="16" width="6" height="6" rx="1"/><rect x="9" y="2" width="6" height="6" rx="1"/><path d="M5 16v-3a1 1 0 0 1 1-1h12a1 1 0 0 1 1 1v3"/><path d="M12 12V8"/>',
    ),
    "Games": (
        "#db2777",
        "gamepad-2",
        '<line x1="6" x2="10" y1="11" y2="11"/><line x1="8" x2="8" y1="9" y2="13"/><line x1="15" x2="15.01" y1="12" y2="12"/><line x1="18" x2="18.01" y1="10" y2="10"/><path d="M17.32 5H6.68a4 4 0 0 0-3.978 3.59l-.017.152C2.604 9.416 2 14.456 2 16a3 3 0 0 0 3 3c1 0 1.5-.5 2-1l1.414-1.414A2 2 0 0 1 9.828 16h4.344a2 2 0 0 1 1.414.586L17 18c.5.5 1 1 2 1a3 3 0 0 0 3-3c0-1.545-.604-6.584-.685-7.258q-.01-.075-.017-.151A4 4 0 0 0 17.32 5"/>',
    ),
    "Loaders": (
        "#0891b2",
        "rocket",
        '<path d="M12 15v5s3.03-.55 4-2c1.08-1.62 0-5 0-5"/><path d="M4.5 16.5c-1.5 1.26-2 5-2 5s3.74-.5 5-2c.71-.84.7-2.13-.09-2.91a2.18 2.18 0 0 0-2.91-.09"/><path d="M9 12a22 22 0 0 1 2-3.95A12.88 12.88 0 0 1 22 2c0 2.72-.78 7.5-6 11a22.4 22.4 0 0 1-4 2z"/><path d="M9 12H4s.55-3.03 2-4c1.62-1.08 5 .05 5 .05"/>',
    ),
    "Game Patches": (
        "#4d7c0f",
        "puzzle",
        '<path d="M15.39 4.39a1 1 0 0 0 1.68-.474 2.5 2.5 0 1 1 3.014 3.015 1 1 0 0 0-.474 1.68l1.683 1.682a2.414 2.414 0 0 1 0 3.414L19.61 15.39a1 1 0 0 1-1.68-.474 2.5 2.5 0 1 0-3.014 3.015 1 1 0 0 1 .474 1.68l-1.683 1.682a2.414 2.414 0 0 1-3.414 0L8.61 19.61a1 1 0 0 0-1.68.474 2.5 2.5 0 1 1-3.014-3.015 1 1 0 0 0 .474-1.68l-1.683-1.682a2.414 2.414 0 0 1 0-3.414L4.39 8.61a1 1 0 0 1 1.68.474 2.5 2.5 0 1 0 3.014-3.015 1 1 0 0 1-.474-1.68l1.683-1.682a2.414 2.414 0 0 1 3.414 0z"/>',
    ),
    "Monitoring & Debugging": (
        "#475569",
        "activity",
        '<path d="M22 12h-2.48a2 2 0 0 0-1.93 1.46l-2.35 8.36a.25.25 0 0 1-.48 0L9.24 2.18a.25.25 0 0 0-.48 0l-2.35 8.36A2 2 0 0 1 4.49 12H2"/>',
    ),
}


@lru_cache(maxsize=None)
def category_fallback_icon(category: str) -> str:
    """Icono vectorial neutral por categoría; nunca se presenta como logo oficial.
    El glifo se deja en sus coordenadas de 24x24 y el viewBox añade 9 de margen por lado:
    a 128 px ocupa unos 73 px centrados, sin `transform` que el visor tenga que entender."""
    color, _, art = _CATEGORY_ART.get(category, _CATEGORY_ART[DEFAULT_CATEGORY])
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128" viewBox="-9 -9 42 42">'
        f'<rect x="-9" y="-9" width="42" height="42" rx="9.2" fill="{color}"/>'
        '<g fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
        f"{art}</g>"
        "</svg>"
    )
    return image_to_icon(svg.encode("utf-8"), strict=True)


def icon_candidates(files, key: str) -> list[str]:
    """Rutas del repo que parecen su icono o logo, la más probable primero.
    `icon0.png` es el icono de las apps de PS4/PS5; después van icon/logo cerca de la raíz."""
    repo = re.sub(r"[^a-z0-9]", "", key.rsplit("/", 1)[-1].lower())
    scored = []
    for path in files:
        parts = path.lower().split("/")
        stem, dot, ext = parts[-1].rpartition(".")
        dirs = parts[:-1]
        if not dot or ext not in ICON_EXTS or ICON_SKIP_WORDS.search(stem):
            continue
        if any(d in ICON_SKIP_DIRS or "sdk" in d or (d.startswith(".") and d != ".github") for d in dirs):
            continue
        flat = re.sub(r"[^a-z0-9]", "", stem)
        if stem == "icon0":
            score = 100
        elif ICON_NAME.fullmatch(stem):
            score = 90
        elif repo and flat == repo:
            score = 80
        elif "favicon" in stem:
            score = 40
        elif "icon" in stem or "logo" in stem:
            score = 75 if repo and repo in flat else 60
        else:
            continue
        score += ICON_EXT_BONUS.get(ext, 0) - 4 * len(dirs)
        scored.append((-score, len(path), path))
    return [path for _, _, path in sorted(scored)]


class GitRepo:
    """Clon superficial sin blobs: baja solo el árbol y, después, las imágenes que se leen.
    Sirve igual para GitHub que para Gitea/Forgejo y no gasta cuota de la API."""

    def __init__(self, key: str, workdir: Path):
        self.dir = workdir
        self._git(
            "clone",
            "--quiet",
            "--depth",
            "1",
            "--filter=blob:none",
            "--no-checkout",
            f"https://{key}.git",
            str(workdir),
            cwd=None,
        )
        self.files: dict[str, str] = {}
        for record in self._git("ls-tree", "-r", "-z", "HEAD").split(b"\0"):
            if not record:
                continue
            meta, path = record.split(b"\t", 1)
            _, kind, blob = meta.split()
            if kind == b"blob":
                self.files[path.decode("utf-8", "replace")] = blob.decode()

    def read(self, path: str) -> bytes:
        return self._git("cat-file", "blob", self.files[path])

    def _git(self, *args, cwd: Path | None | str = "repo") -> bytes:
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}  # repo borrado o privado: error, no pregunta
        result = subprocess.run(
            ["git", *args], cwd=self.dir if cwd == "repo" else cwd, env=env, capture_output=True, timeout=GIT_TIMEOUT
        )
        if result.returncode:
            raise RuntimeError(f"git {args[0]}: {result.stderr.decode('utf-8', 'replace').strip()[:200]}")
        return result.stdout


class IconStore:
    """`icons.json`: {clave: data URI}, el fichero de iconos que lee Payload Manager.

    Es el único que lo lee y lo escribe. El paso `icons` lo usa como almacén de
    trabajo y `build_outputs` lo deja solo con los iconos publicados; un icono
    que se cae así (p. ej. el de un payload cuya primera sync falló) se vuelve a
    sacar de su repo en la siguiente pasada de `icons`."""

    def __init__(self, path: Path):
        self.path = path
        self._data: dict[str, str] = util.read_json(path, {}).get("icons", {})

    def __contains__(self, key) -> bool:
        return key in self._data

    def get(self, key: str) -> str | None:
        return self._data.get(key)

    def add(self, data: str, key: str | None = None) -> str:
        """Guarda un icono; la clave es la de Payload Manager (SHA-256) salvo que el origen traiga la suya."""
        key = key or icon_key(data)
        self._data[key] = data
        return key

    def save(self, keys) -> None:
        """Escribe `icons.json` con esas claves (las que no tiene se ignoran)."""
        util.write_json(self.path, {"icons": {k: self._data[k] for k in sorted(set(keys)) if k in self._data}})


class IconResolver:
    """Decide el icono de cada fuente activa.

    Orden: `icon` de overrides.toml, icono del repo de origen, búsqueda en el repo
    del payload (como mucho cada `ICON_RECHECK_DAYS`) y, si no hay, el de su categoría.
    Devuelve la entrada de `sources/icon-state.json` ({origin, key, ...}) o None (`icon = false`)."""

    def __init__(
        self, paths: Paths, http: Http, store: IconStore, checks: dict, upstream: dict, open_repo=None, today=None
    ):
        self.paths = paths
        self.http = http
        self.store = store
        self.checks = checks  # {clave de fuente: última búsqueda en su repo}; se actualiza aquí
        self.upstream = upstream  # iconos de los orígenes: {icon_key: data URI}
        self.open_repo = open_repo or GitRepo
        self.today = today or util.now_utc().date()

    def resolve(self, slot: dict, old: dict | None) -> dict | None:
        key = slot["key"]
        manual = slot.get("icon")
        if manual is False:
            return None
        if isinstance(manual, str):
            return self._manual(slot, old, raw_image_url(manual.strip()))
        wanted = slot.get("icon_key")
        if isinstance(wanted, str) and wanted:
            data = self.upstream.get(wanted) or self.store.get(wanted)
            if valid_icon(data):
                self.store.add(data, key=wanted)
                return {"origin": "upstream", "key": wanted}
            util.log(
                f"::warning::{key}: el icono {wanted[:12]} del repo de origen no está disponible; lo busco en su repo"
            )
        # Un icono del repo que ya no está en icons.json (la fuente no se publicó) se
        # vuelve a buscar aunque sea pronto, como mucho una vez al día; entre tanto va
        # el de categoría con `retry_auto`, para no olvidar que hay que buscarlo.
        lost_auto = bool(old) and (old.get("origin") == "auto" or old.get("retry_auto") is True)
        last = self.checks.get(key)
        recent = last and (self.today - datetime.fromisoformat(last).date()).days < ICON_RECHECK_DAYS
        if recent:
            if old and old.get("origin") == "auto" and old.get("key") in self.store:
                return old
            if lost_auto and last == self.today.isoformat():
                return {**self.fallback(slot), "retry_auto": True}
            if not lost_auto:
                # El de categoría se rehace siempre: así sigue al dibujo y a la categoría actuales.
                return self.fallback(slot)
        try:
            found = self._search_repo(key, old)
        finally:
            self.checks[key] = self.today.isoformat()
        return found or self.fallback(slot)

    def fallback(self, slot: dict) -> dict:
        category = slot.get("category", DEFAULT_CATEGORY)
        return {"origin": "fallback", "category": category, "key": self.store.add(category_fallback_icon(category))}

    def _manual(self, slot: dict, old: dict | None, url: str) -> dict:
        if old and old.get("origin") == "manual" and old.get("url") == url and old.get("key") in self.store:
            return old
        dest = self.paths.downloads / "icons" / util.slug(slot["key"])
        try:
            self.http.download(url, dest, limit=ICON_MAX_SOURCE)
            data = image_to_icon(dest.read_bytes())
        finally:
            dest.unlink(missing_ok=True)
        return {"origin": "manual", "url": url, "key": self.store.add(data)}

    def _search_repo(self, key: str, old: dict | None) -> dict | None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = self.open_repo(key, Path(tmp) / "repo")
            for path in icon_candidates(repo.files, key)[:ICON_MAX_TRIES]:
                blob = repo.files[path]
                if old and old.get("origin") == "auto" and old.get("blob") == blob and old.get("key") in self.store:
                    return old
                try:
                    raw = repo.read(path)
                    if len(raw) > ICON_MAX_SOURCE:
                        raise ValueError(f"{len(raw)} bytes")
                    data = image_to_icon(raw, strict=True)
                except Exception as err:  # noqa: BLE001 - se prueba el siguiente candidato
                    util.log(f"icons: {key}: descarto {path} ({err})")
                    continue
                return {"origin": "auto", "path": path, "blob": blob, "key": self.store.add(data)}
        return None


def upstream_icons(paths: Paths, http: Http) -> dict[str, str]:
    """Iconos de los repos de origen que los publican (`icons` en upstreams.toml)."""
    out: dict[str, str] = {}
    for upstream in sorted(load_upstreams(paths), key=lambda u: u.get("priority", 99)):
        url = upstream.get("icons")
        if not isinstance(url, str):
            continue
        try:
            document = http.get_json(url)
        except Exception as err:  # noqa: BLE001 - se siguen usando las copias propias
            util.log(f"::warning::{upstream['name']}: no se pudieron leer sus iconos ({err})")
            continue
        icons = document.get("icons") if isinstance(document, dict) else None
        if not isinstance(icons, dict):
            util.log(f"::warning::{upstream['name']}: su icons.json no tiene la forma esperada")
            continue
        for key, data in icons.items():
            if isinstance(key, str) and valid_icon(data) and 0 < len(key.encode("utf-8")) <= 127:
                out.setdefault(key, data)
    return out


def icons(paths: Paths, http: Http, open_repo=GitRepo) -> dict:
    catalog = util.read_json(paths.catalog, None)
    if not catalog:
        raise SystemExit("falta sources/catalog.json: ejecuta antes `discover`")
    import PIL  # noqa: F401 - sin Pillow se para aquí y no a mitad de la búsqueda

    state = util.read_json(paths.icon_state, {})
    checks = util.read_json(paths.icon_checks, {})
    store = IconStore(paths.icons)
    resolver = IconResolver(paths, http, store, checks, upstream_icons(paths, http), open_repo)
    active = {s["key"]: s for s in catalog["sources"] if s["status"] == "active"}
    for key, slot in active.items():
        old = state.get(key)
        try:
            entry = resolver.resolve(slot, old)
        except Exception as err:  # noqa: BLE001 - un repo caído no para el resto
            util.log(f"::warning::{key}: icono no actualizado ({err})")
            keep = old and old.get("origin") != "fallback" and old.get("key") in store
            entry = old if keep else resolver.fallback(slot)
        if entry:
            if entry != old:
                util.log(
                    f"icons: {slot['id']} <- {entry['origin']} {entry.get('path') or entry.get('url') or ''}".rstrip()
                )
            state[key] = entry
        else:
            state.pop(key, None)
    state = {k: v for k, v in sorted(state.items()) if k in active}
    # También las claves del payloads.json publicado, hasta que build_outputs lo regenere.
    used = {e["key"] for e in state.values()}
    used |= {p["icon_key"] for p in util.read_json(paths.payloads, {"payloads": []})["payloads"] if p.get("icon_key")}
    store.save(used)
    util.write_json(paths.icon_state, state)
    util.write_json(paths.icon_checks, checks)
    counts = {
        "with_icon": len(state),
        "without_icon": len(active) - len(state),
        **{o: sum(1 for e in state.values() if e["origin"] == o) for o in ("upstream", "auto", "manual", "fallback")},
    }
    util.log(f"icons: {counts}")
    return counts
