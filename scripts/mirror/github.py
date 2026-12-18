"""Adaptadores del propio repo en GitHub: la Release del mirror y las issues de aviso.

`sync`, `prune` y `discover` los reciben como parámetro; en producción son
estos, que hablan con la API de GitHub por `Http`, y en los tests, versiones en
memoria con la misma interfaz:

- Release: `load(create) -> bool`, `assets` ({nombre: asset}),
  `has(nombre, tamaño, sha256)`, `upload(ruta, nombre, sha256)`, `delete(nombre)`.
- Issues: `open(título, cuerpo) -> bool` (False si no se pudo; nunca lanza).
"""

from __future__ import annotations

import json
import threading
import urllib.parse
from pathlib import Path

from . import util
from .http import Http, HttpError
from .paths import RELEASE_TAG, REPO

ASSETS_PAGE = 100


def download_url(name: str) -> str:
    return f"https://github.com/{REPO}/releases/download/{RELEASE_TAG}/{urllib.parse.quote(name)}"


def asset_digest(asset: dict) -> str | None:
    digest = asset.get("digest") or ""
    return digest[7:].lower() if digest.startswith("sha256:") else None


class MirrorRelease:
    """La Release `payloads-mirror` de este repo. Hiloseguro: sync sube en paralelo."""

    def __init__(self, http: Http, repo: str = REPO, tag: str = RELEASE_TAG):
        self.http = http
        self.repo = repo
        self.tag = tag
        self.api = f"https://api.github.com/repos/{repo}"
        self.release_id: int | None = None
        self.assets: dict[str, dict] = {}
        self._lock = threading.Lock()

    def load(self, create: bool = False) -> bool:
        """Lee la Release y todos sus ficheros; con `create` la crea si no existe.
        Devuelve si existe."""
        self.assets = {}
        try:
            release = self.http.get_json(f"{self.api}/releases/tags/{self.tag}", use_cache=False)
        except HttpError as err:
            if err.status != 404:
                raise
            if not create:
                self.release_id = None
                return False
            body = {
                "tag_name": self.tag,
                "name": "Payloads Mirror",
                "target_commitish": "main",
                "body": "Binarios publicados automáticamente. El catálogo es `payloads.json`.",
            }
            _, _, raw = self.http.request(
                "POST",
                f"{self.api}/releases",
                data=json.dumps(body).encode(),
                headers={"Content-Type": "application/json"},
            )
            release = json.loads(raw)
        self.release_id = release["id"]
        page = 1
        while True:
            batch = self.http.get_json(
                f"{self.api}/releases/{self.release_id}/assets?per_page={ASSETS_PAGE}&page={page}", use_cache=False
            )
            for asset in batch:
                self.assets[asset["name"]] = asset
            if len(batch) < ASSETS_PAGE:
                return True
            page += 1

    def has(self, name: str, size: int, checksum: str) -> bool:
        with self._lock:
            asset = self.assets.get(name)
        if not asset or asset.get("size") != size or asset.get("state", "uploaded") != "uploaded":
            return False
        remote = asset_digest(asset)
        return remote is None or remote == checksum

    def upload(self, path: Path, name: str, checksum: str) -> dict:
        url = (
            f"https://uploads.github.com/repos/{self.repo}/releases/{self.release_id}/assets"
            f"?name={urllib.parse.quote(name)}"
        )
        _, _, raw = self.http.request_file("POST", url, path, headers={"Content-Type": "application/octet-stream"})
        asset = json.loads(raw)
        if asset.get("name") != name or asset.get("size") != path.stat().st_size:
            raise ValueError(f"la subida de {name} no coincide en nombre o tamaño")
        remote = asset_digest(asset)
        if remote and remote != checksum:
            raise ValueError(f"la subida de {name} no coincide en SHA-256")
        with self._lock:
            self.assets[name] = asset
        return asset

    def delete(self, name: str) -> None:
        with self._lock:
            asset = self.assets[name]
        self.http.request("DELETE", f"{self.api}/releases/assets/{asset['id']}")
        with self._lock:
            self.assets.pop(name, None)


class Issues:
    """Issues de aviso en este repo (fallos repetidos, payloads nuevos)."""

    def __init__(self, http: Http, repo: str = REPO):
        self.http = http
        self.url = f"https://api.github.com/repos/{repo}/issues"

    def open(self, title: str, body: str) -> bool:
        """Abre una issue; si no se puede, deja un aviso en el log y devuelve False."""
        try:
            self.http.request(
                "POST",
                self.url,
                data=json.dumps({"title": title, "body": body}).encode(),
                headers={"Content-Type": "application/json"},
            )
        except HttpError as err:
            util.log(f"::warning::no se pudo crear la issue: {err}")
            return False
        util.log(f"issue creada: {title}")
        return True
