"""Paso `icons`: construye `icons.json`, el catálogo de iconos de Payload Manager.

Formato de Payload Manager (CUSTOM_REPOSITORIES.md, «Payload Icons», en
itsPLK/ps5-payload-manager): icons.json = {"icons": {clave: data URI}} con
PNG, JPEG o SVG en base64 de 12 288 caracteres como mucho, sin WebP, unos 128x128.
"""

from __future__ import annotations

import base64
import hashlib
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
    r"""(?:href|xlink:href)\s*=\s*["']\s*(?:https?:|//)""",
    re.I,
)
ICON_NAME = re.compile(r"(app[-_]?)?(icon|logo)([-_]?([0-9x@]+|mark|icon|square|nobg|color))?")


def valid_icon(data) -> bool:
    return isinstance(data, str) and data.startswith(ICON_PREFIXES) and len(data) <= ICON_MAX_CHARS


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
        width, height = float(match[1]), float(match[2])
    else:
        width_match = re.search(r"""\bwidth\s*=\s*["']([\d.]+)(?:px)?["']""", text, re.I)
        height_match = re.search(r"""\bheight\s*=\s*["']([\d.]+)(?:px)?["']""", text, re.I)
        if not width_match or not height_match:
            return None
        width, height = float(width_match[1]), float(height_match[1])
    if width <= 0 or height <= 0:
        return None
    return max(width, height) / min(width, height)


def image_to_icon(raw: bytes, strict: bool = False) -> str:
    """Convierte una imagen en un data URI que Payload Manager acepta. Con `strict`
    (búsqueda automática) rechaza banners y miniaturas: un icono es casi cuadrado."""
    if raw.lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"<") and b"<svg" in raw[:4096]:
        text = raw.decode("utf-8")
        if SVG_UNSAFE.search(text):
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
        img = ImageOps.exif_transpose(opened)
        width, height = img.size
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


_CATEGORY_ART = {
    "Utilities & Tools": (
        "#d97706",
        '<path d="M77 24a24 24 0 0 0 0 34L50 85a12 12 0 1 0 17 17l27-27a24 24 0 0 0 27-27L106 63 91 48l11-15a24 24 0 0 0-25-9Z"/>',
    ),
    "System & Jailbreak": (
        "#dc2626",
        '<path d="M64 23 99 36v25c0 23-15 37-35 45-20-8-35-22-35-45V36l35-13Z"/><path d="m48 63 11 11 22-23"/>',
    ),
    "Graphics & Performance": (
        "#0891b2",
        '<rect x="24" y="28" width="80" height="62" rx="7"/><path d="M42 75 57 59l12 10 22-25M78 44h13v13M64 90v11M47 101h34"/>',
    ),
    "Files & Saves": ("#0284c7", '<path d="M24 42h31l9 10h40v39H24V42Z"/><path d="M24 55h80"/>'),
    "Networking & Servers": (
        "#059669",
        '<path d="m39 41 24-14 25 14v28L63 83 39 69V41Z"/><path d="m39 41 24 14 25-14M63 55v28"/><circle cx="63" cy="55" r="5"/>',
    ),
    "Games": (
        "#e11d48",
        '<path d="M40 41h48l15 16-14 35-25-14-25 14-14-35 15-16Z"/><path d="m52 56 12 12 12-12M64 68v15"/>',
    ),
    "Loaders": ("#ea580c", '<path d="M31 45h66v54H31zM22 45h84"/><path d="M64 26v47m-17-17 17 17 17-17"/>'),
    "Game Patches": ("#65a30d", '<path d="M64 25 74 47l24 3-18 16 5 24-21-12-21 12 5-24-18-16 24-3 10-22Z"/>'),
    "Monitoring & Debugging": (
        "#475569",
        '<circle cx="57" cy="55" r="28"/><path d="m77 76 25 25M42 62l10-12 9 7 13-17"/>',
    ),
}


@lru_cache(maxsize=None)
def category_fallback_icon(category: str) -> str:
    """Icono vectorial neutral por categoría; nunca se presenta como logo oficial."""
    color, art = _CATEGORY_ART.get(category, _CATEGORY_ART[DEFAULT_CATEGORY])
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128" viewBox="0 0 128 128">'
        f'<rect width="128" height="128" rx="27" fill="{color}"/>'
        f'<g fill="none" stroke="#fff" stroke-width="7" stroke-linecap="round" stroke-linejoin="round">{art}</g>'
        "</svg>"
    )
    return image_to_icon(svg.encode("utf-8"), strict=True)


def _fallback_entry(slot: dict, store: dict) -> dict:
    category = slot.get("category", DEFAULT_CATEGORY)
    data = category_fallback_icon(category)
    key = icon_key(data)
    store[key] = data
    return {"origin": "fallback", "category": category, "key": key}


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


def find_repo_icon(key: str, old: dict | None, store: dict, open_repo) -> dict | None:
    with tempfile.TemporaryDirectory() as tmp:
        repo = open_repo(key, Path(tmp) / "repo")
        for path in icon_candidates(repo.files, key)[:ICON_MAX_TRIES]:
            blob = repo.files[path]
            if old and old.get("origin") == "auto" and old.get("blob") == blob and old.get("key") in store:
                return old
            try:
                raw = repo.read(path)
                if len(raw) > ICON_MAX_SOURCE:
                    raise ValueError(f"{len(raw)} bytes")
                data = image_to_icon(raw, strict=True)
            except Exception as err:  # noqa: BLE001 - se prueba el siguiente candidato
                util.log(f"icons: {key}: descarto {path} ({err})")
                continue
            store[icon_key(data)] = data
            return {"origin": "auto", "path": path, "blob": blob, "key": icon_key(data)}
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
        for key, data in (document.get("icons") or {}).items():
            if valid_icon(data) and 0 < len(key.encode("utf-8")) <= 127:
                out.setdefault(key, data)
    return out


def resolve_icon(
    slot: dict, old: dict | None, checks: dict, upstream: dict, store: dict, http: Http, paths: Paths, open_repo, today
) -> dict | None:
    """Orden: `icon` de overrides.toml, icono del repo de origen, búsqueda en el repo del payload."""
    key = slot["key"]
    manual = slot.get("icon")
    if manual is False:
        return None
    if isinstance(manual, str):
        url = raw_image_url(manual.strip())
        if old and old.get("origin") == "manual" and old.get("url") == url and old.get("key") in store:
            return old
        dest = paths.downloads / "icons" / util.slug(key)
        http.download(url, dest, limit=ICON_MAX_SOURCE)
        data = image_to_icon(dest.read_bytes())
        dest.unlink()
        store[icon_key(data)] = data
        return {"origin": "manual", "url": url, "key": icon_key(data)}
    wanted = slot.get("icon_key")
    if wanted:
        data = upstream.get(wanted) or store.get(wanted)
        if valid_icon(data):
            store[wanted] = data
            return {"origin": "upstream", "key": wanted}
        util.log(f"::warning::{key}: el icono {wanted[:12]} del repo de origen no está disponible; lo busco en su repo")
    last = checks.get(key)
    if last and (today - datetime.fromisoformat(last).date()).days < ICON_RECHECK_DAYS:
        if old and old.get("origin") in {"auto", "fallback"} and old.get("key") in store:
            return old
        return _fallback_entry(slot, store)
    try:
        found = find_repo_icon(key, old, store, open_repo)
    except Exception:
        checks[key] = today.isoformat()
        raise
    checks[key] = today.isoformat()
    return found or _fallback_entry(slot, store)


def icons(paths: Paths, http: Http, open_repo=GitRepo) -> dict:
    catalog = util.read_json(paths.catalog, None)
    if not catalog:
        raise SystemExit("falta sources/catalog.json: ejecuta antes `discover`")
    import PIL  # noqa: F401 - sin Pillow se para aquí y no a mitad de la búsqueda

    state = util.read_json(paths.icon_state, {})
    checks = util.read_json(paths.icon_checks, {})
    store = util.read_json(paths.icons, {}).get("icons", {})
    upstream = upstream_icons(paths, http)
    today = util.now_utc().date()
    active = {s["key"]: s for s in catalog["sources"] if s["status"] == "active"}
    for key, slot in active.items():
        old = state.get(key)
        try:
            entry = resolve_icon(slot, old, checks, upstream, store, http, paths, open_repo, today)
        except Exception as err:  # noqa: BLE001 - un repo caído no para el resto
            util.log(f"::warning::{key}: icono no actualizado ({err})")
            entry = old if old and old.get("key") in store else _fallback_entry(slot, store)
        if entry:
            if entry != old:
                util.log(
                    f"icons: {slot['id']} <- {entry['origin']} {entry.get('path') or entry.get('url') or ''}".rstrip()
                )
            state[key] = entry
        else:
            state.pop(key, None)
    state = {k: v for k, v in sorted(state.items()) if k in active}
    # También las claves del payloads.json publicado, hasta que sync lo regenere.
    used = {e["key"] for e in state.values()}
    used |= {p["icon_key"] for p in util.read_json(paths.payloads, {"payloads": []})["payloads"] if p.get("icon_key")}
    util.write_json(paths.icons, {"icons": {k: store[k] for k in sorted(used) if k in store}})
    util.write_json(paths.icon_state, state)
    util.write_json(paths.icon_checks, checks)
    counts = {
        "with_icon": len(state),
        "without_icon": len(active) - len(state),
        **{o: sum(1 for e in state.values() if e["origin"] == o) for o in ("upstream", "auto", "manual", "fallback")},
    }
    util.log(f"icons: {counts}")
    return counts
