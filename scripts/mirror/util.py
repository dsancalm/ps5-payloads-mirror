"""Utilidades compartidas: registro, fechas, JSON atómico e identidad de fuentes."""

from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path


def log(*parts) -> None:
    print(*parts, flush=True)


def now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def read_json(path: Path, default):
    try:
        with open(path, encoding="utf-8") as stream:
            return json.load(stream)
    except FileNotFoundError:
        return default


def _replace(path: Path, text: str, newline: str | None = None) -> None:
    """Escritura atómica: o queda el fichero nuevo entero o el anterior."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline=newline) as stream:
            stream.write(text)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def write_json(path: Path, value) -> None:
    _replace(path, json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def write_text(path: Path, text: str) -> bool:
    """Escribe solo si cambia; devuelve True si cambió."""
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return False
    _replace(path, text, newline="")
    return True


REPO_URL = re.compile(r"^https?://([^/\s]+)/([^/\s]+)/([^/\s#?]+)")


def source_key(url: str | None) -> str | None:
    """`https://GitHub.com/Owner/Repo/releases` -> `github.com/owner/repo`."""
    if not isinstance(url, str):
        return None
    match = REPO_URL.match(url.strip())
    if not match:
        return None
    host, owner, repo = (part.lower() for part in match.groups())
    repo = repo.removesuffix(".git")
    if host in {"api.github.com", "raw.githubusercontent.com", "codeload.github.com"}:
        return None
    return f"{host}/{owner}/{repo}"


def manual_key(url: str | None) -> str | None:
    """Como `source_key`, pero conserva `#variante`: así un repo puede ofrecer más de un payload.
    Solo para `sources/manual/`; en la URL de un origen, `#readme` no es otra fuente."""
    key = source_key(url)
    variant = url.partition("#")[2].strip().lower() if key else ""
    return f"{key}#{variant}" if variant else key


def repo_key(key: str) -> str:
    """La clave sin `#variante`."""
    return key.partition("#")[0]


def repo_url(key: str, display: str | None = None) -> str:
    """URL de navegador del repo; conserva las mayúsculas si se conocen."""
    key = repo_key(key)
    if source_key(display) == key:
        host, owner, repo = REPO_URL.match(display.strip()).groups()
        return f"https://{host.lower()}/{owner}/{repo.removesuffix('.git')}"
    return f"https://{key}"


def slug(text: str) -> str:
    out = re.sub(r"[^a-z0-9._]+", "-", (text or "").lower())
    out = re.sub(r"^[-._]+|[-._]+$", "", out)
    out = re.sub(r"\.{2,}", ".", out)
    return out[:127] or "payload"


def no_mentions(text: str) -> str:
    """Para texto ajeno en una issue: una `@usuario` notificaría a esa persona."""
    return re.sub(r"@(?=\w)", "@\u200b", text)


def cell(text: str | None, limit: int = 140) -> str:
    text = re.sub(r"\s+", " ", text or "").strip().replace("|", "\\|")
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"
