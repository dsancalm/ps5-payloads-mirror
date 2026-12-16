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


# ─── JSON y texto ───────────────────────────────────────────────────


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
    """Escribe solo si cambia (y de forma atómica); devuelve True si cambió."""
    old = path.read_text(encoding="utf-8") if path.exists() else None
    if old == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as stream:
            stream.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return True


# ─── Identidad de una fuente ────────────────────────────────────────

REPO_URL = re.compile(r"^https?://([^/\s]+)/([^/\s]+)/([^/\s#?]+)")


def source_key(url: str | None) -> str | None:
    """`https://GitHub.com/Owner/Repo/releases` -> `github.com/owner/repo`."""
    if not isinstance(url, str) or not url:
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
    if isinstance(display, str) and source_key(display) == key:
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


def cell(text: str | None, limit: int = 140) -> str:
    text = re.sub(r"\s+", " ", text or "").strip().replace("|", "\\|")
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"
