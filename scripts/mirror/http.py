"""Cliente HTTP mínimo con caché ETag, reintentos y respeto al rate limit.

Hiloseguro: el paso `sync` lo usa desde varios hilos a la vez.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import random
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


class _NoCrossHostAuthRedirect(urllib.request.HTTPRedirectHandler):
    """No reenvía `Authorization` cuando una redirección cambia de host:
    `urlopen` copia las cabeceras de la petición original tal cual."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlparse(newurl).hostname != urllib.parse.urlparse(req.full_url).hostname:
            for name in list(new.headers) + list(new.unredirected_hdrs):
                if name.lower() == "authorization":
                    new.remove_header(name)
        return new


_OPENER = urllib.request.build_opener(_NoCrossHostAuthRedirect())
# `urlopen` usa el opener global; así todas las llamadas de este módulo pasan
# por el manejador de redirecciones que no filtra credenciales a otro host.
urllib.request.install_opener(_OPENER)


class HttpError(Exception):
    def __init__(self, status: int, url: str, body: str = "", headers: dict | None = None):
        super().__init__(f"HTTP {status} en {url}: {body[:200]}")
        self.status = status
        self.url = url
        self.headers = headers or {}

    def rate_limited(self) -> bool:
        """True si GitHub nos está limitando (429 o 403 con cuota agotada)."""
        if self.status == 429:
            return True
        if self.status == 403:
            remaining = self.headers.get("X-RateLimit-Remaining") or self.headers.get("x-ratelimit-remaining")
            return remaining == "0" or "rate limit" in str(self).lower()
        return False


def _retry_after(headers: dict) -> float | None:
    """Segundos a esperar según `Retry-After` o `X-RateLimit-Reset`."""
    raw = headers.get("Retry-After") or headers.get("retry-after")
    if raw:
        try:
            return max(0.0, float(raw))
        except ValueError:
            try:
                when = datetime.strptime(raw, "%a, %d %b %Y %H:%M:%S %Z")
                return max(0.0, (when.replace(tzinfo=timezone.utc) - datetime.now(timezone.utc)).total_seconds())
            except ValueError:
                return None
    reset = headers.get("X-RateLimit-Reset") or headers.get("x-ratelimit-reset")
    if reset:
        try:
            return max(0.0, float(reset) - time.time())
        except ValueError:
            return None
    return None


class Http:
    """Cliente mínimo con caché ETag para las APIs de releases."""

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

    def _count_call(self) -> None:
        with self._lock:
            self.calls += 1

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

    def request(
        self, method: str, url: str, data: bytes | None = None, headers: dict | None = None, timeout: int = 60
    ) -> tuple[int, dict, bytes]:
        last: Exception | None = None
        for attempt in range(1, self.attempts + 1):
            req = urllib.request.Request(url, data=data, method=method, headers=self._headers(url, headers))
            try:
                self._count_call()
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    return resp.status, dict(resp.headers), resp.read()
            except urllib.error.HTTPError as err:
                body = err.read().decode("utf-8", "replace")
                if err.code == 304:
                    return 304, dict(err.headers), b""
                http_err = HttpError(err.code, url, body, dict(err.headers))
                if http_err.rate_limited() or err.code in RETRYABLE:
                    last = http_err
                    if attempt < self.attempts and self._wait(url, http_err, attempt):
                        continue
                raise http_err from None
            except (urllib.error.URLError, http.client.HTTPException, TimeoutError, ConnectionError) as err:
                last = err
                if attempt < self.attempts:
                    time.sleep(2 * attempt)
        raise HttpError(0, url, str(last))

    def request_file(
        self, method: str, url: str, path: Path, headers: dict | None = None, timeout: int = 600
    ) -> tuple[int, dict, bytes]:
        """Sube un fichero del disco sin cargarlo entero en memoria.

        `http.client` lee el objeto fichero por bloques; solo hay que darle el
        `Content-Length` a mano porque urllib no lo deduce de un fichero.
        """
        size = path.stat().st_size
        hdrs = dict(headers or {})
        hdrs.setdefault("Content-Length", str(size))
        last: Exception | None = None
        for attempt in range(1, self.attempts + 1):
            try:
                with open(path, "rb") as stream:
                    req = urllib.request.Request(url, data=stream, method=method, headers=self._headers(url, hdrs))
                    self._count_call()
                    with urllib.request.urlopen(req, timeout=timeout) as resp:
                        return resp.status, dict(resp.headers), resp.read()
            except urllib.error.HTTPError as err:
                body = err.read().decode("utf-8", "replace")
                http_err = HttpError(err.code, url, body, dict(err.headers))
                if http_err.rate_limited() or err.code in RETRYABLE:
                    last = http_err
                    if attempt < self.attempts and self._wait(url, http_err, attempt):
                        continue
                raise http_err from None
            except (urllib.error.URLError, http.client.HTTPException, TimeoutError, ConnectionError) as err:
                last = err
                if attempt < self.attempts:
                    time.sleep(3 * attempt)
        raise HttpError(0, url, str(last))

    def get_json(self, url: str, use_cache: bool = True):
        with self._lock:
            cached = self.cache.get(url) if use_cache else None
        extra = {"If-None-Match": cached["etag"]} if cached and cached.get("etag") else None
        status, headers, body = self.request("GET", url, headers=extra)
        if status == 304 and cached:
            return cached["body"]
        value = json.loads(body.decode("utf-8"))
        etag = headers.get("ETag") or headers.get("Etag")
        if use_cache and etag:
            with self._lock:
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
                body = err.read().decode("utf-8", "replace")
                last = HttpError(err.code, url, body, dict(err.headers))
                if not (last.rate_limited() or err.code in RETRYABLE):
                    break
                if attempt < self.attempts:
                    if self._wait(url, last, attempt):
                        continue
                break
            except (urllib.error.URLError, http.client.HTTPException, TimeoutError, ConnectionError) as err:
                last = HttpError(0, url, f"descarga: {err}")
            if attempt < self.attempts:
                time.sleep(3 * attempt)
        raise last

    def _download_once(self, url: str, dest: Path, limit: int) -> tuple[int, str]:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        digest = hashlib.sha256()
        size = 0
        self._count_call()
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
