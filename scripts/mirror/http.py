"""Cliente HTTP con caché ETag, reintentos y respeto al rate limit. Hiloseguro: `sync` lo usa en paralelo."""

from __future__ import annotations

import contextlib
import hashlib
import http.client
import json
import random
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import util
from .paths import MAX_DOWNLOAD, USER_AGENT

MAX_RATE_WAIT = 120  # segundos: nunca se espera más de esto por una sola petición
RETRYABLE = (408, 429, 500, 502, 503, 504)
NETWORK_BACKOFF = 2  # segundos por intento tras un error de red
NETWORK_ERRORS = (urllib.error.URLError, http.client.HTTPException, TimeoutError, ConnectionError, ssl.SSLError)


class _NoCrossHostAuthRedirect(urllib.request.HTTPRedirectHandler):
    """No reenvía `Authorization` cuando una redirección cambia de host:
    `urlopen` copia las cabeceras de la petición original tal cual."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlparse(newurl).scheme not in ("http", "https"):  # urllib seguiría a ftp://
            raise urllib.error.HTTPError(newurl, code, f"redirección no permitida a {newurl}", headers, fp)
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlparse(newurl).hostname != urllib.parse.urlparse(req.full_url).hostname:
            new.remove_header("Authorization")  # `Request` guarda las cabeceras capitalizadas
        return new


# Global: así todo `urlopen` pasa por el manejador de arriba.
urllib.request.install_opener(urllib.request.build_opener(_NoCrossHostAuthRedirect()))


def _lower(headers) -> dict:
    """Las cabeceras no distinguen grafía (un proxy puede reescribirla)."""
    return {k.lower(): v for k, v in (headers or {}).items()}


class HttpError(Exception):
    def __init__(self, status: int, url: str, body: str = "", headers: dict | None = None):
        super().__init__(f"HTTP {status} en {url}: {body[:200]}")
        self.status = status
        self.headers = _lower(headers)

    def rate_limited(self) -> bool:
        if self.status == 429:
            return True
        if self.status == 403:
            remaining = self.headers.get("x-ratelimit-remaining")
            return remaining == "0" or "rate limit" in str(self).lower()
        return False


def _retry_after(headers: dict) -> float | None:
    raw = headers.get("retry-after")
    if raw:
        try:
            return max(0.0, float(raw))
        except ValueError:
            try:
                when = datetime.strptime(raw, "%a, %d %b %Y %H:%M:%S %Z")
                return max(0.0, (when.replace(tzinfo=timezone.utc) - datetime.now(timezone.utc)).total_seconds())
            except ValueError:
                return None
    reset = headers.get("x-ratelimit-reset")
    if reset and headers.get("x-ratelimit-remaining") == "0":  # GitHub lo manda en todas las respuestas
        try:
            return max(0.0, float(reset) - time.time())
        except ValueError:
            return None
    return None


class Http:
    def __init__(self, token: str | None = None, cache_path: Path | None = None, attempts: int = 3):
        self.token = token
        self.cache_path = cache_path
        self.cache = util.read_json(cache_path, {}) if cache_path else {}
        self.attempts = attempts
        self.calls = 0
        self._lock = threading.Lock()

    def save_cache(self) -> None:
        if self.cache_path:
            with self._lock:
                util.write_json(self.cache_path, self.cache)

    def _open(self, req: urllib.request.Request, timeout: int):
        if req.type not in ("http", "https"):  # urllib también abre file://: un forge ajeno leería el disco
            raise ValueError(f"esquema no permitido: {req.full_url}")
        with self._lock:
            self.calls += 1
        return urllib.request.urlopen(req, timeout=timeout)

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

    def _wait(self, url: str, err: HttpError, attempt: int) -> bool:
        """Espera antes de reintentar; no viola un Retry-After demasiado largo."""
        requested = _retry_after(err.headers)
        if requested is not None and requested > MAX_RATE_WAIT:
            util.log(
                f"::warning::Retry-After de {requested:.0f} s excede el límite de espera; "
                f"no reintento {url} (HTTP {err.status})"
            )
            return False
        wait = 2 * attempt if requested is None else requested
        wait = min(wait + random.uniform(0, 0.5), MAX_RATE_WAIT)
        util.log(f"::notice::esperando {wait:.0f} s antes de reintentar {url} (HTTP {err.status})")
        time.sleep(wait)
        return True

    def _retrying(self, url: str, once):
        """Ejecuta `once()` con los reintentos comunes a todas las peticiones:
        espera y reintenta con rate limit, 5xx, 408 y errores de red; el resto
        de errores HTTP se lanzan al momento como `HttpError` (un 304 se devuelve
        como respuesta: es la caché ETag). Sin respuesta tras los intentos: HttpError(0)."""
        last: Exception | None = None
        for attempt in range(1, self.attempts + 1):
            try:
                return once()
            except urllib.error.HTTPError as err:
                try:
                    body = err.read().decode("utf-8", "replace")
                except (OSError, http.client.HTTPException):  # corte al leer el cuerpo: cuenta el código
                    body = ""
                if err.code == 304:
                    return 304, dict(err.headers), b""
                http_err = HttpError(err.code, url, body, dict(err.headers))
                if not (http_err.rate_limited() or err.code in RETRYABLE):
                    raise http_err from None
                if attempt < self.attempts and self._wait(url, http_err, attempt):
                    continue
                raise http_err from None
            except http.client.InvalidURL:  # es una HTTPException, pero reintentar no la arregla
                raise
            except NETWORK_ERRORS as err:
                last = err
                if attempt < self.attempts:
                    time.sleep(NETWORK_BACKOFF * attempt)
        raise HttpError(0, url, str(last))

    def request(
        self, method: str, url: str, data: bytes | Path | None = None, headers: dict | None = None, timeout: int = 60
    ) -> tuple[int, dict, bytes]:
        """Devuelve las cabeceras en minúsculas. Un `data` que es un fichero se sube por bloques desde el disco;
        urllib no deduce su `Content-Length`."""
        headers = dict(headers or {})
        if isinstance(data, Path):
            headers.setdefault("Content-Length", str(data.stat().st_size))

        def once():
            with open(data, "rb") if isinstance(data, Path) else contextlib.nullcontext(data) as body:
                req = urllib.request.Request(url, data=body, method=method, headers=self._headers(url, headers))
                with self._open(req, timeout) as resp:
                    return resp.status, dict(resp.headers), resp.read()

        status, response_headers, body = self._retrying(url, once)
        return status, _lower(response_headers), body

    def get_json(self, url: str, use_cache: bool = True):
        with self._lock:
            cached = self.cache.get(url) if use_cache else None
        extra = {"If-None-Match": cached["etag"]} if cached and cached.get("etag") else None
        status, headers, body = self.request("GET", url, headers=extra)
        if status == 304 and cached:
            return cached["body"]
        value = json.loads(body.decode("utf-8"))
        etag = headers.get("etag")
        if use_cache and etag:
            with self._lock:
                self.cache[url] = {"etag": etag, "body": value}
        return value

    def get_text(self, url: str) -> str:
        _, _, body = self.request("GET", url)
        return body.decode("utf-8")

    def download(self, url: str, dest: Path, limit: int = MAX_DOWNLOAD) -> tuple[int, str]:
        """Descarga a `dest` y devuelve (bytes, sha256). Sin token: las URLs de
        descarga redirigen a otro host y no deben recibir credenciales.
        Más de `limit` bytes: ValueError (no se reintenta)."""
        dest.parent.mkdir(parents=True, exist_ok=True)

        def once():
            digest, size = hashlib.sha256(), 0
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with self._open(req, 300) as resp, open(dest, "wb") as out:
                for chunk in iter(lambda: resp.read(1 << 16), b""):
                    size += len(chunk)
                    if size > limit:
                        raise ValueError(f"descarga mayor de {limit} bytes")
                    digest.update(chunk)
                    out.write(chunk)
            return size, digest.hexdigest()

        return self._retrying(url, once)
