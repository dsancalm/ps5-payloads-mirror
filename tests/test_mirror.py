"""Tests sin red: un cliente HTTP falso sirve los repos de origen, y la Release del
mirror y las issues son adaptadores en memoria (los de GitHub se prueban aparte)."""

import base64
import contextlib
import hashlib
import http.client
import http.server
import io
import json
import os
import random
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from mirror import discover, github, icons, licenses, outputs, published, slots, sync, util
from mirror.__main__ import main as mirror_main
from mirror.http import Http, HttpError
from mirror.paths import DEFAULT_CATEGORY, MAX_DOWNLOAD, RELEASE_TAG, REPO, Paths

# Las pruebas provocan avisos a propósito: sin el prefijo "::warning::" el CI no los
# convierte en anotaciones, que quedan para avisos reales.
_log = util.log
util.log = lambda *parts: _log(*(str(p).replace("::warning::", "aviso: ") for p in parts))

REPO_ROOT = Path(__file__).resolve().parents[1]
EMPTY = {"payloads": []}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def tmpdir(test: unittest.TestCase) -> Path:
    path = Path(tempfile.mkdtemp())
    test.addCleanup(shutil.rmtree, path, True)
    return path


def gh_api(repo: str) -> str:
    return f"https://api.github.com/repos/{repo}/releases?per_page=30"


class MemoryRelease:
    """La Release del mirror en memoria: el otro adaptador de `github.MirrorRelease`."""

    def __init__(self, *names):
        self.exists = bool(names)
        self.assets = {name: {"name": name, "size": 1, "sha256": "x"} for name in names}
        self.uploads: list[str] = []
        self.deleted: list[str] = []

    def load(self, create=False):
        self.exists = self.exists or create
        return self.exists

    def has(self, name, size, checksum):
        asset = self.assets.get(name)
        return bool(asset) and asset["size"] == size and asset["sha256"] == checksum

    def upload(self, path, name, checksum):
        data = path.read_bytes()
        self.assets[name] = {"name": name, "size": len(data), "sha256": sha(data)}
        self.uploads.append(name)
        return self.assets[name]

    def delete(self, name):
        del self.assets[name]
        self.deleted.append(name)


class MemoryIssues:
    """Las issues en memoria: el otro adaptador de `github.Issues`."""

    def __init__(self):
        self.opened: list[dict] = []
        self.fail_next = False

    def open(self, title, body):
        if self.fail_next:
            self.fail_next = False
            return False
        self.opened.append({"title": title, "body": body})
        return True

    add = open  # comentar en la que ya está abierta se prueba en GitHubAdapterTests


class FakeHttp(Http):
    """Sirve JSON y ficheros de los repos de origen desde diccionarios."""

    def __init__(self, json_routes=None, text_routes=None, files=None):
        super().__init__(token="test-token")
        self.json_routes = json_routes or {}
        self.text_routes = text_routes or {}
        self.files = files or {}
        self.release = MemoryRelease()
        self.issues = MemoryIssues()

    def add_release(self, url, tag, assets, base="https://dl.example"):
        """Lista en `url` una release con `assets` [(nombre, bytes)] descargables."""
        release = {"tag_name": tag, "published_at": "2026-12-01T10:00:00Z", "assets": []}
        for i, (name, data) in enumerate(assets, 1):
            link = f"{base}/{tag}/{name}"
            asset = {"id": i, "name": name, "size": len(data), "digest": "sha256:" + sha(data)}
            release["assets"].append({**asset, "browser_download_url": link})
            self.files[link] = data
        self.json_routes[url] = [release]
        return release

    def get_json(self, url, use_cache=True):
        self.calls += 1
        route = url
        # Una ruta sin `&page=` sirve la primera página.
        if route not in self.json_routes and "&page=1" in route:
            route = route.replace("&page=1", "")
        if route not in self.json_routes:
            raise HttpError(404, url)
        value = self.json_routes[route]
        if isinstance(value, Exception):
            raise value
        return json.loads(json.dumps(value))

    def get_text(self, url):
        if url not in self.text_routes:
            raise HttpError(404, url)
        return self.text_routes[url]

    def download(self, url, dest, limit=MAX_DOWNLOAD):
        data = self.files[url]
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        return len(data), sha(data)

    def request(self, method, url, data=None, headers=None, timeout=60):
        raise AssertionError(f"petición inesperada {method} {url}")


def run_sync(paths, http, publish=True, only=None):
    """Lo que hace `mirror.py sync`: sync y, al publicar, payloads.json."""
    report = sync.sync(paths, http, publish=publish, only=only, release=http.release, issues=http.issues)
    if publish:
        outputs.build_outputs(paths)
    return report


class FakeResponse:
    """Lo que devuelve `urlopen`."""

    status = 200

    def __init__(self, body=b'{"ok":true}', headers=None):
        self.stream = io.BytesIO(body)
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, size=-1):
        return self.stream.read(size)


def http_error(code, headers=None, body=b""):
    stream = body if hasattr(body, "read") else io.BytesIO(body)
    return urllib.error.HTTPError("https://x", code, "error", headers or {}, stream)


@contextlib.contextmanager
def serving(*responses):
    """`urlopen` devuelve (o lanza) cada respuesta por turno; los reintentos no esperan."""
    with (
        patch("mirror.http.urllib.request.urlopen", side_effect=responses) as open_url,
        patch("mirror.http.time.sleep") as sleep,
        patch("mirror.http.random.uniform", return_value=0),
    ):
        yield open_url, sleep


class HttpTests(unittest.TestCase):
    url = "https://api.github.com/repos/example/repo"

    def setUp(self):
        self.tmp = tmpdir(self)

    def test_a_rate_limit_or_a_5xx_waits_what_the_server_asks_and_retries(self):
        reset = str(int(time.time()) + 30)
        for error, low, high in (
            (http_error(429, {"Retry-After": "7"}), 7, 7),
            # Un proxy puede reescribir la grafía (Go entrega `X-Ratelimit-Reset`).
            (http_error(403, {"X-Ratelimit-Remaining": "0", "X-Ratelimit-Reset": reset}), 20, 30),
            (http_error(403, body=b"You have exceeded a secondary rate limit"), 2, 2),
            # GitHub envía X-RateLimit-* en todas las respuestas, también en un 503 pasajero.
            (http_error(503, {"X-RateLimit-Remaining": "4990", "X-RateLimit-Reset": reset}), 2, 2),
        ):
            with self.subTest(error.code), serving(error, FakeResponse()) as (_, sleep):
                self.assertEqual(Http(attempts=2).request("GET", self.url)[0], 200)
            self.assertTrue(low <= sleep.call_args.args[0] <= high, sleep.call_args)

    def test_long_retry_after_is_not_violated_or_retried_early(self):
        with serving(http_error(429, {"Retry-After": "300"})) as (open_url, sleep), self.assertRaises(HttpError):
            Http(attempts=3).request("GET", self.url)
        self.assertEqual(open_url.call_count, 1)
        sleep.assert_not_called()

    def test_etag_is_sent_back_and_304_returns_the_cached_body(self):
        for spelling in ("ETag", "etag"):
            with self.subTest(spelling):
                first = FakeResponse(b'[{"tag_name": "v1"}]', {spelling: '"abc"'})
                with serving(first, http_error(304)) as (open_url, _):
                    http = Http(attempts=1)
                    self.assertEqual(http.get_json(self.url), [{"tag_name": "v1"}])
                    self.assertEqual(http.get_json(self.url), [{"tag_name": "v1"}])
                self.assertEqual(open_url.call_args.args[0].get_header("If-none-match"), '"abc"')

    def test_the_token_only_goes_to_the_github_api(self):
        sent = {}

        def capture(request, timeout):
            sent[request.full_url] = request.get_header("Authorization")
            return FakeResponse()

        http = Http(token="SECRET", attempts=1)
        with patch("mirror.http.urllib.request.urlopen", side_effect=capture):
            for url in (
                "https://api.github.com/repos/o/r/releases",
                "https://uploads.github.com/repos/o/r/releases/1/assets",
                "https://codeberg.org/api/v1/repos/o/r/releases",
                "https://raw.githubusercontent.com/o/r/main/catalog.json",
            ):
                http.request("GET", url)
            Http(attempts=1).request("GET", "https://api.github.com/anonymous")  # sin token, sin cabecera
            http.download("https://github.com/o/r/releases/download/v1/p.elf", self.tmp / "p")
        self.assertEqual(
            [url.split("/")[2] for url, auth in sent.items() if auth], ["api.github.com", "uploads.github.com"]
        )

    def redirecting_server(self, location):
        """Servidor local: `/y` redirige a `location` (con `{port}`) y lo demás responde `ok`."""
        seen = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/y":
                    self.send_response(302)
                    self.send_header("Location", location.format(port=server.server_address[1]))
                    self.end_headers()
                    return
                seen["headers"] = dict(self.headers)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, *_args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_address[1]}/y", seen

    def test_redirect_to_another_host_does_not_forward_authorization(self):
        url, seen = self.redirecting_server("http://localhost:{port}/x")  # 127.0.0.1 -> localhost: otro host
        status, _headers, body = Http().request("GET", url, headers={"Authorization": "Bearer SECRET"})
        self.assertEqual((status, body), (200, b"ok"))
        self.assertNotIn("Authorization", seen["headers"])
        url, seen = self.redirecting_server("http://127.0.0.1:{port}/x")
        Http().request("GET", url, headers={"Authorization": "Bearer SECRET"})
        self.assertEqual(seen["headers"].get("Authorization"), "Bearer SECRET")  # al mismo host, sí

    def test_a_redirect_to_another_scheme_is_not_followed(self):
        url, _ = self.redirecting_server("ftp://127.0.0.1:1/p.elf")
        with self.assertRaises(HttpError) as raised:
            Http(attempts=1).download(url, self.tmp / "out")
        self.assertEqual(raised.exception.status, 302)

    def test_a_file_is_uploaded_as_a_stream_and_sent_whole_again_on_retry(self):
        path = self.tmp / "payload.elf"
        path.write_bytes(b"large binary content")
        sent = []

        def capture(request, timeout):
            self.assertEqual(timeout, 600)
            self.assertFalse(isinstance(request.data, bytes))
            self.assertEqual(request.get_header("Content-length"), "20")
            if not sent:  # la conexión se corta a mitad de la subida
                sent.append(request.data.read(5))
                raise urllib.error.URLError("connection reset")
            sent.append(request.data.read())
            return FakeResponse(b"uploaded")

        with patch("mirror.http.urllib.request.urlopen", side_effect=capture), patch("mirror.http.time.sleep"):
            result = Http(attempts=2).request("POST", "https://uploads.github.com/upload", path, timeout=600)
        self.assertEqual((result[0], result[2]), (200, b"uploaded"))
        self.assertEqual(sent, [b"large", b"large binary content"])

    def test_download_returns_size_and_sha256(self):
        with serving(FakeResponse(b"x" * 70000)):
            self.assertEqual(Http().download("https://dl/x", self.tmp / "new" / "x"), (70000, sha(b"x" * 70000)))
        self.assertEqual((self.tmp / "new" / "x").read_bytes(), b"x" * 70000)  # crea el directorio

    def test_download_retries_server_errors_and_cut_connections(self):
        class TlsCut(FakeResponse):
            def read(self, size=-1):
                raise ssl.SSLError(1, "[SSL: DECRYPTION_FAILED_OR_BAD_RECORD_MAC]")

        class BodyCut(io.BytesIO):
            def read(self, *_args):
                raise ConnectionResetError("reset")

        for first in (http_error(503), http_error(502, body=BodyCut()), TlsCut()):  # un 5xx cortado cuenta
            with self.subTest(first), serving(first, FakeResponse(b"ok")):
                self.assertEqual(Http(attempts=2).download("https://dl/x", self.tmp / "x")[0], 2)

    def test_only_http_and_https_urls_are_fetched(self):
        # Un forge ajeno podría dar `file:///proc/self/environ` y acabaría en la Release pública.
        secret = self.tmp / "secret"
        secret.write_text("GITHUB_TOKEN=x")
        http = Http(attempts=3)
        for fetch in (lambda url: http.request("GET", url), lambda url: http.download(url, self.tmp / "out")):
            for url in (secret.as_uri(), "ftp://example.org/p.elf"):
                with self.subTest(url), self.assertRaises(ValueError):
                    fetch(url)
        self.assertFalse((self.tmp / "out").exists())

    def test_what_a_retry_cannot_fix_fails_at_once(self):
        for response, error in (
            (FakeResponse(b"x" * 100), ValueError),  # más que `limit`
            (http.client.InvalidURL("URL can't contain control characters"), http.client.InvalidURL),
            (http_error(404, body=b"private repository"), HttpError),
        ):
            with self.subTest(error), serving(response, FakeResponse()) as (open_url, _):
                with self.assertRaises(error) as raised:
                    Http(attempts=3).download("https://dl/x", self.tmp / "x", limit=50)
                self.assertEqual(open_url.call_count, 1)
        self.assertEqual(raised.exception.status, 404)
        self.assertIn("private repository", str(raised.exception))


UPSTREAMS = (
    '[[upstream]]\nname = "orig"\nlabel = "original"\ncatalog = "https://raw/orig.json"\n'
    'priority = 1\nids_are_stable = true\nicons = "https://raw/orig-icons.json"\n\n'
    '[[upstream]]\nname = "atlas"\nlabel = "atlas"\ncatalog = "https://raw/atlas.json"\n'
    'hints = "https://raw/atlas.toml"\npriority = 3\nids_are_stable = true\n'
)
OVERRIDES = '["github.com/bad/pirate"]\nskip = true\nreason = "piratería"\n'


class Workspace(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir(self)
        (self.tmp / "sources" / "manual").mkdir(parents=True)
        for name in ("README.md", "README.es.md", "THIRD-PARTY-NOTICES.md"):
            shutil.copy(REPO_ROOT / name, self.tmp / name)
        (self.tmp / "sources" / "manual" / "additional.json").write_text("[]")
        self.paths = Paths(self.tmp)
        self.paths.upstreams.write_text(UPSTREAMS)
        self.paths.overrides.write_text(OVERRIDES)

    def add_override(self, text):
        with open(self.paths.overrides, "a") as stream:
            stream.write("\n" + text + "\n")

    def remove_overrides(self):
        self.paths.overrides.write_text(OVERRIDES)

    def catalog(self):
        return {s["key"]: s for s in json.loads(self.paths.catalog.read_text())["sources"]}

    def edit_slot(self, slot_id, **fields):
        catalog = util.read_json(self.paths.catalog, {})
        next(s for s in catalog["sources"] if s["id"] == slot_id).update(fields)
        util.write_json(self.paths.catalog, catalog)

    def discover_with(self, orig):
        discover.discover(
            self.paths, FakeHttp(json_routes={"https://raw/orig.json": orig, "https://raw/atlas.json": EMPTY})
        )

    def published_ids(self):
        return [p["id"] for p in json.loads(self.paths.payloads.read_text())["payloads"]]

    def publish_copies(self, days):
        """Da una copia a cada id de `days` ({id: fecha}) y devuelve lo que publica payloads.json."""
        record = {"source_direct": "d", "version": "1"}
        state = {i: {**record, "filename": i, "last_update": d, "checksum": sha(i.encode())} for i, d in days.items()}
        util.write_json(self.paths.state, state)
        return outputs.build_outputs(self.paths)["payloads"]

    def write_sync_report(self, finished="2026-12-15T12:00:00+00:00", **fields):
        report = {"publish": True, "finished": finished, "counts": {}, "results": []}
        util.write_json(self.paths.sync_report, report | fields)


class UnitTests(unittest.TestCase):
    def test_source_key_normalizes(self):
        for url, key in (
            ("https://GitHub.com/Owner/Repo/releases", "github.com/owner/repo"),
            ("https://github.com/o/r.git", "github.com/o/r"),
            ("https://codeberg.org/a/b", "codeberg.org/a/b"),
            ("https://raw.githubusercontent.com/a/b/main/x.json", None),
            ("not a url", None),
        ):
            self.assertEqual(util.source_key(url), key, url)

    def test_slug_matches_payload_manager_charset(self):
        self.assertEqual(util.slug("Disk Space Analyzer"), "disk-space-analyzer")
        self.assertEqual(util.slug("..ps5_tool!!"), "ps5_tool")
        self.assertRegex(util.slug("Ñandú v2.0"), r"^[a-z0-9._-]+$")

    def test_hint_regex_follows_version(self):
        rx = sync.hint_regex("ps5upload-13.1.20.elf", "v13.1.20")
        self.assertTrue(rx.match("ps5upload-13.1.23.elf"))
        self.assertFalse(rx.match("ps5upload-13.1.23.zip"))

    def test_pick_asset(self):
        slot = {"key": "github.com/someone/coolpayload", "name": "coolpayload", "hints": []}
        pattern = {"asset_pattern": r"^special\.elf$"}
        previous = {"previous_asset": "cool-1.2.elf", "previous_version": "v1.2"}
        lite = {"previous_asset": "cool-lite.elf"}  # sin versión
        for names, extra, kw, picked in (
            (["coolpayload-ps4.elf", "coolpayload-ps5.elf", "coolpayload-helper.elf"], {}, {}, "coolpayload-ps5.elf"),
            (["a.elf", "special.elf"], pattern, {}, "special.elf"),  # asset_pattern gana...
            (["a.elf"], pattern, {}, None),  # ...y puede no encontrar nada
            (["other-ps5.elf", "cool-1.3.elf"], {}, previous, "cool-1.3.elf"),  # sigue el nombre anterior
            (["README.md", "source.tar.gz"], {}, {}, None),
            (["cool-ps5.elf", "cool-lite.elf"], {}, lite, "cool-lite.elf"),
            (["cool-ps5.elf", "cool-lite.elf"], {"asset_pattern": "ps5"}, lite, "cool-ps5.elf"),
            (["coolpayload.elf", "coolpayload-prospero.elf"], {}, {}, "coolpayload-prospero.elf"),
            (["x.elf", "coolpayload.elf"], {}, {}, "coolpayload.elf"),  # palabras del repo
            (["coolpayload-debug.elf", "coolpayload-final-build.elf"], {}, {}, "coolpayload-final-build.elf"),
            (["coolpayload.bin", "coolpayload.elf"], {}, {}, "coolpayload.elf"),
            (["coolpayload.elf", "coolpayload.bin"], {"hints": [{"asset": "old.bin"}]}, {}, "coolpayload.bin"),
            (["other-ps4.elf"], {}, {}, None),  # nada que se parezca: mejor fallar que publicar otro
        ):
            with self.subTest(names=names, extra=extra, kw=kw):
                assets = [{"name": n, "browser_download_url": "u/" + n} for n in names]
                asset = sync.pick_asset(assets, {**slot, **extra}, **kw)
                self.assertEqual(asset and asset["name"], picked)

    def test_version_is_the_tag_unless_it_is_a_build_number(self):
        rel = {"tag_name": "48007192576", "name": "Nightly build", "published_at": "2026-12-08T07:05:20Z"}
        for tag, version in (
            ("v1.2", "v1.2"),
            ("20261208", "20261208"),
            ("48007192576", "2026.12.08"),
            ("", "Nightly build"),
        ):
            self.assertEqual(sync.release_version({**rel, "tag_name": tag}), version)

    def test_missing_descriptions_get_a_neutral_fallback(self):
        key = "github.com/example/payload"
        self.assertEqual(outputs.payload_description({"key": key}), "Community PS5 payload from example.")
        self.assertEqual(outputs.payload_description({"key": key, "description": "  Reviewed.  "}), "Reviewed.")

    def test_cell_escapes_pipes_and_truncates(self):
        self.assertEqual(util.cell("a | b\nc"), "a \\| b c")
        self.assertTrue(util.cell("x" * 300).endswith("…"))

    def test_replace_block_appends_missing_markers(self):
        out = outputs.replace_block("# T\n", "<!-- A -->", "<!-- B -->", "body")
        self.assertIn("<!-- A -->\nbody\n<!-- B -->", out)

    def test_only_manual_keys_keep_the_variant(self):
        url = "https://github.com/O/Repo#Debug"
        self.assertEqual(util.manual_key(url), "github.com/o/repo#debug")
        self.assertEqual(util.manual_key("https://github.com/O/Repo#"), "github.com/o/repo")
        self.assertEqual(util.source_key(url), "github.com/o/repo")  # un `#readme` de un origen no es otra fuente
        self.assertEqual(util.repo_url("github.com/o/repo#debug", url), "https://github.com/O/Repo")

    def test_real_overrides_skip_known_duplicates(self):
        overrides = slots.load_overrides(Paths(REPO_ROOT))
        self.assertTrue(overrides["github.com/hsgod/ps5-fpsunlocker-gta6"]["skip"])
        self.assertNotIn("github.com/hsgod/vicetuner", overrides)

    def test_generated_files_lists_what_the_workflow_commits(self):
        with patch("sys.stdout", io.StringIO()) as out:
            self.assertEqual(mirror_main(["generated-files"]), 0)
        listed = out.getvalue().split()
        for name in ("payloads.json", "icons.json", "README.md", "sources/catalog.json", "sources/licenses.json"):
            self.assertIn(name, listed)
        self.assertNotIn("reports/sync-report.json", listed)


ORIG = {
    "payloads": [
        {
            "id": "cool",
            "name": "Cool",
            "source": "https://github.com/A/Cool/releases",
            "description": "desde el original",
            "category": "Loaders",
            "icon_key": "abc",
        },
    ]
}
ATLAS = {
    "payloads": [
        {
            "id": "cool",
            "name": "Cool atlas",
            "source": "https://github.com/a/cool",
            "url": "https://github.com/a/cool/releases/download/v1/cool-v1.elf",
            "description": "atlas",
        },
        {
            "id": "extra",
            "name": "Extra",
            "source": "https://github.com/b/extra",
            "url": "https://github.com/b/extra/releases/download/v2/extra.elf",
        },
        {"id": "pirate", "name": "Pirate", "source": "https://github.com/bad/pirate"},
    ]
}


class DiscoverWorkspace(Workspace):
    third = EMPTY  # el catálogo de un tercer origen, si se añade con `add_third`

    def http(self, orig=ORIG, atlas=ATLAS):
        return FakeHttp(
            json_routes={
                "https://raw/orig.json": orig,
                "https://raw/atlas.json": atlas,
                "https://raw/tercero.json": self.third,
            },
            text_routes={
                "https://raw/atlas.toml": '["https://github.com/b/extra"]\nasset_pattern = "^extra"\ntrack_prerelease = true\n'
            },
        )

    def discover(self, **kw):
        return discover.discover(self.paths, self.http(**kw))

    def only_atlas(self, *repos, name="Tool"):
        return {
            "orig": EMPTY,
            "atlas": {"payloads": [{"name": name, "source": "https://github.com/" + r} for r in repos]},
        }

    def add_third(self, third):
        self.third = third
        self.paths.upstreams.write_text(
            UPSTREAMS
            + '\n[[upstream]]\nname = "tercero"\nlabel = "tercero"\ncatalog = "https://raw/tercero.json"\npriority = 4\n'
        )

    def remove_third(self):
        self.paths.upstreams.write_text(UPSTREAMS)


class DiscoverTests(DiscoverWorkspace):
    def test_merge_priority_dedupe_and_exclusions(self):
        self.assertEqual(self.discover()["total"], 3)
        cat = self.catalog()
        cool = cat["github.com/a/cool"]
        self.assertEqual(
            (cool["name"], cool["description"], cool["seen_in"], cool["icon_key"]),  # el original gana a atlas
            ("Cool", "desde el original", ["original", "atlas"], "abc"),
        )
        extra = cat["github.com/b/extra"]
        self.assertEqual((extra["asset_pattern"], extra["include_prereleases"]), ("^extra", True))
        self.assertEqual(extra["category"], DEFAULT_CATEGORY)
        self.assertEqual(cat["github.com/bad/pirate"]["status"], "excluded")

    def test_ids_never_change_once_assigned(self):
        self.discover()
        self.discover(
            orig={"payloads": [{"id": "cool-renamed", "name": "Cool 2", "source": "https://github.com/a/cool"}]}
        )
        self.assertEqual(self.catalog()["github.com/a/cool"]["id"], "cool")
        self.discover(**self.only_atlas("b/tool"))
        self.discover(**self.only_atlas("a/tool", "b/tool"))  # una fuente nueva no toma un id en uso
        ids = {k: v["id"] for k, v in self.catalog().items() if k.endswith("/tool")}
        self.assertEqual(ids, {"github.com/a/tool": "tool-a", "github.com/b/tool": "tool"})

    def test_new_sources_open_one_issue_but_not_on_first_run(self):
        http = self.http()
        discover.discover(self.paths, http, open_issue=True, issues=http.issues)
        self.assertEqual(http.issues.opened, [])
        http = self.http(**self.only_atlas("c/new", "d/another", name="Tool by @octocat"))
        result = discover.discover(self.paths, http, open_issue=True, issues=http.issues)
        self.assertEqual(sorted(result["new"]), ["github.com/c/new", "github.com/d/another"])
        [issue] = http.issues.opened
        self.assertEqual(issue["title"], "Nuevos payloads detectados")  # fijo: por él se reutiliza la issue abierta
        self.assertIn("github.com/c/new", issue["body"])
        self.assertIn("github.com/d/another", issue["body"])
        self.assertIn("Tool by @\u200boctocat", issue["body"])  # el nombre ajeno no menciona a nadie

    def test_failed_or_shrunk_upstream_keeps_previous_snapshot(self):
        self.discover(atlas=HttpError(500, "x"))  # sin copia anterior: discover sigue
        self.assertEqual(json.loads(self.paths.catalog.read_text())["upstreams"][1]["status"], "error")
        big = {"payloads": [{"name": f"p{i}", "source": f"https://github.com/o/p{i}"} for i in range(20)]}
        self.discover(atlas=big)
        self.discover(atlas={"payloads": big["payloads"][:13]})  # pierde el 35 %
        self.assertEqual(sum(1 for k in self.catalog() if k.startswith("github.com/o/")), 20)
        self.assertEqual(json.loads(self.paths.catalog.read_text())["upstreams"][1]["status"], "shrunk")
        self.discover(atlas=HttpError(500, "x"))
        self.assertEqual(sum(1 for k in self.catalog() if k.startswith("github.com/o/")), 20)
        self.assertEqual(self.catalog()["github.com/o/p0"]["seen_in"], ["atlas"])  # de la copia, no huérfana

    def test_a_catalog_of_at_least_10_may_lose_up_to_30_percent(self):
        ten = [{"name": f"p{i}", "source": f"https://github.com/o/p{i}"} for i in range(10)]
        for before, after, status in ((10, 7, "ok"), (10, 6, "shrunk"), (9, 1, "ok")):
            with self.subTest(before=before, after=after):
                self.discover(atlas={"payloads": ten[:before]})
                self.discover(atlas={"payloads": ten[:after]})
                self.assertEqual(json.loads(self.paths.catalog.read_text())["upstreams"][1]["status"], status)

    def test_unchanged_discover_keeps_generated_timestamp(self):
        self.discover()
        first = self.paths.catalog.read_text()
        with patch.object(util, "now_utc", return_value=util.now_utc() + timedelta(hours=1)):
            self.discover()
        self.assertEqual(self.paths.catalog.read_text(), first)

    def test_id_collisions_get_owner_suffix_within_the_schema_length(self):
        self.discover(**self.only_atlas("one/ftpsrv", "two/ftpsrv", name="ftpsrv"))
        self.assertLessEqual({"ftpsrv", "ftpsrv-two"}, {s["id"] for s in self.catalog().values()})
        self.discover(**self.only_atlas("a/r1", "a/r2", name="x" * 200))
        ids = {s["id"] for k, s in self.catalog().items() if k.startswith("github.com/a/")}
        self.assertEqual(len(ids), 2)
        self.assertLessEqual(max(map(len, ids)), 127)  # maxLength de payloads.schema.json

    def test_same_name_from_different_repos_gets_author(self):
        tailscale = "https://github.com/{}/ps5-tailscale"
        payloads = [
            {"id": "ps5-tailscale", "name": "ps5-tailscale", "source": tailscale.format("holdmysocks")},
            {"id": "ps5-tailscale-2", "name": "ps5-tailscale", "source": tailscale.format("neokuze")},
            {"id": "solo", "name": "Solo", "source": "https://github.com/s/solo"},
            {"name": "ps5-tailscale", "source": "https://github.com/bad/pirate"},  # excluida: no cuenta
        ]
        for _ in range(2):  # una segunda pasada no vuelve a añadir el autor
            self.discover(orig=EMPTY, atlas={"payloads": payloads})
            cat = self.catalog()
            for key, name in (
                ("holdmysocks/ps5-tailscale", "ps5-tailscale (holdmysocks)"),
                ("neokuze/ps5-tailscale", "ps5-tailscale (neokuze)"),
                ("s/solo", "Solo"),
                ("bad/pirate", "ps5-tailscale"),
            ):
                self.assertEqual(cat["github.com/" + key]["name"], name)
        # el id no cambia: sale del nombre de origen
        ids = (cat["github.com/holdmysocks/ps5-tailscale"]["id"], cat["github.com/neokuze/ps5-tailscale"]["id"])
        self.assertEqual(ids, ("ps5-tailscale", "ps5-tailscale-2"))

    def test_renamed_repo_carried_over_keeps_its_suffix_once(self):
        self.discover(**self.only_atlas("a/tool", "b/tool"))
        self.discover(**self.only_atlas("a/tool"))  # b/tool sigue, ya distinguido
        self.assertEqual(self.catalog()["github.com/b/tool"]["name"], "Tool (b)")
        self.assertEqual(self.catalog()["github.com/a/tool"]["name"], "Tool")  # ya no choca con nadie

    # Un dato raro en un catálogo de origen o en overrides.toml no detiene discover ni entra en el catálogo.

    def test_non_string_fields_are_dropped_instead_of_crashing(self):
        weird = {
            "name": 123,
            "description": {"not": "text"},
            "icon_key": 5,
            "category": ["Loaders"],
            "author": None,
            "include_prereleases": "yes",
            "source": "https://github.com/a/weird",
        }
        self.discover(
            orig={"payloads": [weird, {"name": "ok", "source": "https://github.com/a/ok", "description": "texto"}]}
        )
        cat = self.catalog()
        self.assertEqual(cat["github.com/a/weird"]["name"], "weird")  # cae al nombre del repo
        for field in ("description", "icon_key", "include_prereleases"):
            self.assertNotIn(field, cat["github.com/a/weird"])
        self.assertEqual(cat["github.com/a/ok"]["description"], "texto")

    def test_wrong_or_unknown_override_fields_are_warned_about_and_ignored(self):
        self.add_override(
            '["github.com/a/cool"]\nname = 7\nasset_pattern = 3\ninclude_prereleases = "yes"\nskip = "false"\n'
            'nmae = "Typo"\ndescription = "Bien"\nicon = false\n\n["github.com/b/extra"]\nskip = true\nreason = 5'
        )
        logged = []
        with patch.object(util, "log", lambda *parts: logged.append(" ".join(map(str, parts)))):
            self.discover()
        warned = [line.split("'")[3] for line in logged if "overrides.toml" in line]
        self.assertEqual(warned, ["name", "asset_pattern", "include_prereleases", "skip", "nmae", "reason"])
        cool, extra = self.catalog()["github.com/a/cool"], self.catalog()["github.com/b/extra"]
        self.assertEqual((cool["name"], cool["status"]), ("Cool", "active"))
        self.assertNotIn("asset_pattern", cool)
        self.assertNotIn("include_prereleases", cool)
        self.assertEqual((extra["status"], extra["reason"]), ("excluded", "excluido a mano"))

    def test_a_broken_override_pattern_stops_discover(self):
        self.add_override('["github.com/a/cool"]\nasset_pattern = "^[unclosed"')
        with self.assertRaisesRegex(ValueError, "asset_pattern"):
            self.discover()

    def test_a_broken_upstream_hint_pattern_is_ignored(self):
        http = self.http()
        http.text_routes["https://raw/atlas.toml"] = (
            '["https://github.com/b/extra"]\nasset_pattern = "^[bad"\ntrack_prerelease = true\n'
        )
        discover.discover(self.paths, http)
        extra = self.catalog()["github.com/b/extra"]
        self.assertNotIn("asset_pattern", extra)
        self.assertTrue(extra["include_prereleases"])


THIRD = {
    "payloads": [
        {"name": "Solo tercero", "source": "https://github.com/j/only"},
        {"name": "Extra del tercero", "source": "https://github.com/b/extra"},  # también en atlas
    ]
}


class OrphanTests(DiscoverWorkspace):
    """Fuentes que ningún origen lista ya (huérfanas) u orígenes quitados, a lo largo de varias ejecuciones."""

    def extra(self):
        return self.catalog()["github.com/b/extra"]

    def test_removing_an_upstream_drops_what_only_it_listed_even_if_overridden(self):
        self.add_third(THIRD)
        self.add_override('["github.com/j/only"]\nid = "only-fixed"\nname = "Solo fijo"')
        self.discover()
        only = self.catalog()["github.com/j/only"]
        self.assertEqual((only["seen_in"], only["name"]), (["tercero"], "Solo fijo"))
        self.remove_third()
        for _ in range(2):  # tampoco vuelve en la ejecución siguiente
            self.discover()
            self.assertNotIn("github.com/j/only", self.catalog())
        self.assertEqual(self.extra()["seen_in"], ["atlas"])  # lo tiene otro origen
        self.assertIn("github.com/a/cool", self.catalog())

    def test_an_active_orphan_is_kept_even_if_its_last_upstream_goes(self):
        self.add_third({"payloads": THIRD["payloads"][:1]})
        self.discover()
        self.discover(atlas=EMPTY)
        self.assertEqual((self.extra()["status"], self.extra()["seen_in"]), ("active", []))
        self.remove_third()
        self.discover(atlas=EMPTY)
        self.assertIn("github.com/b/extra", self.catalog())

    def test_a_skipped_orphan_is_kept_while_its_skip_stays(self):
        # b/extra es como hsgod/ps5-fpsunlocker-gta6: lo listaba un origen, lo excluimos y el origen lo quitó.
        for key in ("github.com/z/never", "github.com/b/extra"):
            with self.subTest(key):
                self.add_override(f'["{key}"]\nskip = true')
                self.discover()
                self.discover(atlas=EMPTY)
                self.assertEqual((self.catalog()[key]["status"], self.catalog()[key]["seen_in"]), ("excluded", []))
                self.remove_overrides()
                self.discover(atlas=EMPTY)
                self.assertNotIn(key, self.catalog())

    def test_an_orphan_drops_what_a_removed_override_set(self):
        self.add_override('["github.com/b/extra"]\nname = "Renamed"\ncategory = "Games"')
        self.discover()
        self.discover(atlas=EMPTY)  # huérfana: la corrección sigue
        self.assertEqual((self.extra()["name"], self.extra()["category"]), ("Renamed", "Games"))
        self.remove_overrides()
        self.discover(atlas=EMPTY)
        self.assertEqual((self.extra()["name"], self.extra()["category"]), ("Extra", DEFAULT_CATEGORY))
        self.assertNotIn("overridden", self.extra())

    def test_an_orphan_from_an_older_catalog_keeps_its_corrected_values(self):
        self.add_override('["github.com/b/extra"]\nname = "Renamed"')
        self.discover()
        catalog = util.read_json(self.paths.catalog, {})
        for slot in catalog["sources"]:
            slot.pop("overridden", None)  # catálogo de antes de este campo
        util.write_json(self.paths.catalog, catalog)
        self.discover(atlas=EMPTY)
        self.assertNotIn("overridden", self.extra())
        self.remove_overrides()
        self.discover(atlas=EMPTY)
        self.assertEqual(self.extra()["name"], "Renamed")  # no se sabe el original

    def test_an_override_added_to_an_orphan_can_be_undone(self):
        self.discover()
        self.discover(atlas=EMPTY)  # huérfana, sin corrección
        self.add_override('["github.com/b/extra"]\nname = "Renamed"')
        self.discover(atlas=EMPTY)
        self.assertEqual(self.extra()["name"], "Renamed")
        self.remove_overrides()
        self.discover(atlas=EMPTY)
        self.assertEqual(self.extra()["name"], "Extra")

    def test_an_override_id_only_names_new_sources(self):
        self.discover()
        self.add_override('["github.com/b/extra"]\nid = "renamed-id"\n\n["github.com/c/new"]\nid = "chosen"')
        self.discover(atlas={"payloads": [*ATLAS["payloads"], {"name": "New", "source": "https://github.com/c/new"}]})
        self.assertEqual(self.extra()["id"], "extra")  # el publicado no cambia
        self.assertEqual(self.catalog()["github.com/c/new"]["id"], "chosen")


def make_zip(members) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return buf.getvalue()


class SyncTests(Workspace):
    def setUp(self):
        super().setUp()
        self.discover_with(
            {
                "payloads": [
                    {"name": "Cool", "source": "https://github.com/a/cool/releases", "description": "Cool payload"},
                    {"name": "Zipped", "source": "https://codeberg.org/z/zipped", "extract_file": "inner.elf"},
                    {"name": "Broken", "source": "https://github.com/x/broken"},
                ]
            }
        )

    def http(self, version="v1.0", data=b"\x7fELF-cool-1", release=None):
        http = FakeHttp()
        http.add_release(gh_api("a/cool"), version, [(f"cool-{version}.elf", data), ("cool-ps4.elf", b"x")])
        zipped = make_zip({"inner.elf": b"\x7fELF-zipped", "readme.txt": b"hola"})
        url = "https://codeberg.org/api/v1/repos/z/zipped/releases?limit=30"
        del http.add_release(url, "2.0", [("zipped.zip", zipped)])["assets"][0]["digest"]  # Gitea no lo publica
        http.release = release or http.release
        return http

    def test_dry_run_plans_without_writing(self):
        http = self.http()
        report = run_sync(self.paths, http, publish=False)
        self.assertEqual((report["counts"]["planned"], report["counts"]["failed"]), (2, 1))
        self.assertFalse(self.paths.payloads.exists())
        self.assertEqual(http.release.uploads, [])
        self.assertFalse(self.paths.state.exists() or self.paths.failure_state.exists())  # ni cuenta fallos
        run_sync(self.paths, http)
        http.release.delete("cool_v1.0.elf")
        run_sync(self.paths, self.http(release=http.release), publish=False, only="zipped")
        self.assertNotIn("cool_v1.0.elf", http.release.assets)  # tampoco sube lo que falta de las demás

    def test_publish_then_unchanged_then_update_then_prune(self):
        http = self.http()
        report = run_sync(self.paths, http)
        self.assertEqual(report["counts"], {"unchanged": 0, "updated": 2, "planned": 0, "failed": 1, "excluded": 1})
        release = http.release
        by_id = {p["id"]: p for p in json.loads(self.paths.payloads.read_text())["payloads"]}
        self.assertEqual(sorted(by_id), ["cool", "zipped"])
        self.assertEqual(
            (by_id["cool"]["filename"], by_id["cool"]["checksum"]), ("cool_v1.0.elf", sha(b"\x7fELF-cool-1"))
        )
        self.assertTrue(by_id["cool"]["url"].endswith("/releases/download/payloads-mirror/cool_v1.0.elf"))
        self.assertEqual(by_id["zipped"]["checksum"], sha(b"\x7fELF-zipped"))
        self.assertEqual(sorted(release.uploads), ["cool_v1.0.elf", by_id["zipped"]["filename"]])
        self.assertIn("cool_v1.0.elf", self.paths.sums.read_text())
        outputs.render(self.paths)
        en, es = (self.paths.readmes[lang].read_text() for lang in ("en", "es"))
        for text_en, text_es in (
            ("| **Cool** | `v1.0` | Cool payload |",) * 2,
            ("Description | Updated | Source | Download |", "Descripción | Actualizado | Fuente | Descarga |"),
            ("[Download](https://github.com/", "[Descargar](https://github.com/"),
            ("**2 payloads published**", "**2 payloads publicados**"),
            ("(README.es.md)", "(README.md)"),  # enlace a la otra lengua
        ):
            self.assertIn(text_en, en)
            self.assertIn(text_es, es)
        self.assertNotIn("Descargar", en)
        self.assertNotRegex(en + es, r"Visto en|\| Seen in")  # columna quitada

        report = run_sync(self.paths, self.http(release=release))  # sin cambios: nada se sube
        self.assertEqual((report["counts"]["unchanged"], len(release.uploads)), (2, 2))

        run_sync(self.paths, self.http("v1.1", b"\x7fELF-cool-2", release))
        self.assertIn("cool_v1.1.elf", release.assets)
        # dentro del margen no se borra nada, solo se anota
        self.assertEqual(outputs.prune(self.paths, release, apply=True), [])
        self.assertIn("cool_v1.0.elf", json.loads(self.paths.retired.read_text()))
        self.assertEqual(outputs.prune(self.paths, release, apply=False, grace_hours=0), ["cool_v1.0.elf"])
        self.assertIn("cool_v1.0.elf", release.assets)
        outputs.prune(self.paths, release, apply=True, grace_hours=0)
        self.assertNotIn("cool_v1.0.elf", release.assets)
        self.assertEqual(json.loads(self.paths.retired.read_text()), {})

    def test_a_file_published_again_is_not_left_retired_when_prune_fails(self):
        http = self.http()
        run_sync(self.paths, http)
        self.edit_slot("cool", status="excluded")
        run_sync(self.paths, http)
        with patch.object(util, "now_utc", return_value=util.now_utc() - timedelta(hours=25)):
            outputs.prune(self.paths, http.release, apply=True)
        self.edit_slot("cool", status="active")
        run_sync(self.paths, http)  # vuelve a publicarse y `prune` no llega a correr
        self.assertEqual(util.read_json(self.paths.retired, {}), {})
        self.edit_slot("cool", status="excluded")
        run_sync(self.paths, http)
        self.assertEqual(outputs.prune(self.paths, http.release, apply=True), [])  # vuelve a esperar 24 h

    def test_reupload_with_same_version_gets_new_name(self):
        http = self.http()
        run_sync(self.paths, http, only="cool")
        http = self.http(data=b"\x7fELF-cool-1-fixed", release=http.release)
        http.json_routes[gh_api("a/cool")][0]["assets"][0]["id"] = 99  # el autor re-sube el fichero
        run_sync(self.paths, http, only="cool")
        self.assertRegex(util.read_json(self.paths.state, {})["cool"]["filename"], r"^cool_v1\.0_[0-9a-f]{8}\.elf$")

    def test_build_number_tag_is_published_as_date_once(self):
        http = self.http("48007192576")
        run_sync(self.paths, http, only="cool")
        report = run_sync(self.paths, self.http("48007192576", release=http.release), only="cool")
        self.assertEqual(report["counts"]["unchanged"], 1)
        self.assertEqual(http.release.uploads, ["cool_2026.12.01.elf"])

    def test_with_only_another_payload_missing_from_the_release_is_uploaded_again(self):
        http = self.http()
        run_sync(self.paths, http)
        zipped = util.read_json(self.paths.state, {})["zipped"]["filename"]
        http.release.delete(zipped)
        run_sync(self.paths, http, only="cool")
        self.assertIn(zipped, http.release.assets)

    def test_a_new_extract_file_correction_applies_to_an_unchanged_zip(self):
        orig = {"payloads": [{"id": "z", "name": "Z", "source": "https://github.com/z/z"}]}
        self.discover_with(orig)
        http = FakeHttp()
        zipped = make_zip({"z.elf": b"\x7fELF-old-loader", "out/z.bin": b"BIN-the-real-payload"})
        http.add_release(gh_api("z/z"), "v1", [("z.zip", zipped)])
        run_sync(self.paths, http)
        self.add_override('["github.com/z/z"]\nextract_file = "z.bin"')
        self.discover_with(orig)
        self.assertEqual(run_sync(self.paths, http)["counts"]["updated"], 1)
        self.assertEqual(
            json.loads(self.paths.payloads.read_text())["payloads"][0]["checksum"], sha(b"BIN-the-real-payload")
        )
        # Ya aplicada (por nombre sin carpeta, como la extracción), la siguiente pasada no descarga.
        self.assertEqual(run_sync(self.paths, http)["counts"]["unchanged"], 1)

    def test_a_broken_asset_pattern_fails_only_that_payload(self):
        self.edit_slot("cool", asset_pattern="^[broken")
        report = run_sync(self.paths, self.http(), publish=False)
        self.assertEqual((report["counts"]["failed"], report["counts"]["planned"]), (2, 1))
        cool = next(r for r in report["results"] if r["id"] == "cool")
        self.assertIn("asset_pattern", cool["reason"])

    def test_the_file_an_upstream_points_to_is_the_one_published(self):
        lite = "https://github.com/o/{0}/releases/download/v1/{0}-lite.elf"
        self.discover_with(
            {
                "payloads": [
                    {"name": "Tool", "source": "https://github.com/o/tool", "source_direct": lite.format("tool")},
                    {"name": "Kit", "source": "https://github.com/o/kit", "url": lite.format("kit")},
                ]
            }
        )
        http = FakeHttp()
        for name in ("tool", "kit"):
            http.add_release(
                gh_api(f"o/{name}"), "v2", [(f"{name}-ps5.elf", b"A"), (f"{name}-lite.elf", name.encode())]
            )
        run_sync(self.paths, http)
        state = util.read_json(self.paths.state, {})
        self.assertEqual(
            {k: v["source_asset"] for k, v in state.items()}, {"tool": "tool-lite.elf", "kit": "kit-lite.elf"}
        )

    def test_a_download_that_does_not_match_its_listing_is_rejected(self):
        http = self.http()
        http.files["https://dl.example/v1.0/cool-v1.0.elf"] = b"\x7fELF-cool-X"  # mismo tamaño, otro SHA-256
        # «zipped» viene de Gitea, sin digest: solo queda el tamaño
        http.json_routes["https://codeberg.org/api/v1/repos/z/zipped/releases?limit=30"][0]["assets"][0]["size"] += 1
        self.assertEqual(run_sync(self.paths, http)["counts"]["failed"], 3)
        self.assertEqual(http.release.uploads, [])

    def test_odd_characters_in_a_tag_do_not_reach_the_file_name(self):
        run_sync(self.paths, self.http("v1.0 beta/2"), only="cool")
        self.assertEqual(util.read_json(self.paths.state, {})["cool"]["filename"], "cool_v1.0-beta-2.elf")

    def test_an_empty_catalog_deletes_nothing(self):
        util.write_json(self.paths.payloads, EMPTY)
        release = MemoryRelease("cool_v1.0.elf")
        self.assertEqual(outputs.prune(self.paths, release, apply=True, grace_hours=0), [])
        self.assertEqual(list(release.assets), ["cool_v1.0.elf"])


class ParallelSyncTests(Workspace):
    def test_sync_processes_independent_sources_concurrently(self):
        self.discover_with({"payloads": [{"name": f"P{i}", "source": f"https://github.com/o/p{i}"} for i in range(4)]})
        barrier = threading.Barrier(4, timeout=5)  # solo se abre si las cuatro consultas van a la vez

        class ConcurrentHttp(FakeHttp):
            def get_json(self, url, use_cache=True):
                barrier.wait()
                return super().get_json(url, use_cache)

        http = ConcurrentHttp()
        for i in range(4):
            http.add_release(gh_api(f"o/p{i}"), "v1", [(f"p{i}.elf", b"x")])
        self.assertEqual(run_sync(self.paths, http, publish=False)["counts"]["planned"], 4)


class FailureTrackingTests(Workspace):
    URL = gh_api("a/cool")

    def setUp(self):
        super().setUp()
        self.discover_with({"payloads": [{"name": "Cool", "source": "https://github.com/a/cool"}]})
        self.http = FakeHttp()

    def fail_sync(self, status=404, times=1, error=None):
        self.http.json_routes[self.URL] = error or HttpError(status, self.URL)
        for _ in range(times):
            run_sync(self.paths, self.http)

    def failures(self):
        return util.read_json(self.paths.failure_state, {})

    def test_a_streak_of_failures_opens_one_issue_and_keeps_the_published_copy(self):
        self.fail_sync(times=2)
        self.assertEqual(self.http.issues.opened, [])
        self.fail_sync(times=3)  # la issue sale al tercer fallo y no se repite
        self.assertEqual(self.failures()["cool"]["failures"], 5)
        self.http.add_release(self.URL, "v1.0", [("cool.elf", b"\x7fELF-cool")])
        run_sync(self.paths, self.http)
        self.assertEqual(self.failures(), {})  # un éxito pone el contador a cero
        self.fail_sync(times=3)  # una racha nueva abre otra issue
        first, second = self.http.issues.opened
        self.assertIn("Payload con fallos repetidos: cool", first["title"])
        self.assertIn("todavía no tiene ninguna copia publicada", first["body"])
        self.assertIn("no lo excluye ni lo borra", first["body"])
        self.assertIn("sigue publicada su última copia buena", second["body"])
        self.assertEqual(self.published_ids(), ["cool"])
        outputs.prune(self.paths, self.http.release, apply=True)
        self.assertIn("cool_v1.0.elf", self.http.release.assets)
        self.http.add_release(self.URL, "v1.0", [("cool.elf", b"\x7fELF-cool")])
        run_sync(self.paths, self.http)
        self.assertEqual(self.failures(), {})  # volver sin cambios también lo pone a cero

    def test_an_issue_that_could_not_be_opened_is_retried(self):
        self.http.issues.fail_next = True
        octocat = LookupError("ningún fichero de la release @octocat encaja")
        self.fail_sync(times=3, error=octocat)
        self.assertEqual(self.http.issues.opened, [])
        self.fail_sync(error=octocat)
        [issue] = self.http.issues.opened
        self.assertIn("release @\u200boctocat encaja", issue["body"])  # el error ajeno no menciona a nadie

    def test_transient_errors_do_not_count(self):
        for status in (0, 429, 503):  # sin respuesta, rate limit, 5xx
            self.fail_sync(status)
            self.assertEqual(self.failures(), {}, status)
        self.fail_sync(404, times=2)
        self.fail_sync(503)  # tampoco pone el contador a cero
        self.assertEqual(self.failures()["cool"]["failures"], 2)
        self.fail_sync(404)
        self.assertEqual(len(self.http.issues.opened), 1)

    def test_sources_no_longer_active_are_forgotten(self):
        self.http.add_release(self.URL, "v1.0", [("cool.elf", b"\x7fELF-cool")])
        run_sync(self.paths, self.http)
        self.fail_sync()
        self.edit_slot("cool", status="excluded")
        run_sync(self.paths, self.http)
        self.assertEqual((self.failures(), util.read_json(self.paths.state, {})), ({}, {}))


class LicenseTests(Workspace):
    """Cada repo publicado tiene su licencia registrada, y uno sin licencia clara avisa sin dejar de publicarse."""

    API = "https://api.github.com/repos/a/"

    def setUp(self):
        super().setUp()
        urls = [f"https://github.com/a/{name}" for name in ("mit", "none", "odd")] + ["https://forge.example/a/gitea"]
        self.orig = {"payloads": [{"name": u.rsplit("/", 1)[1], "source": u} for u in urls]}
        self.discover_with(self.orig)
        self.publish_copies(dict.fromkeys(("mit", "none", "odd", "gitea"), "2026-12-01"))
        self.http = FakeHttp()
        self.http.json_routes = {
            self.API + "mit": {"license": {"spdx_id": "MIT"}},
            self.API + "none": {"license": None},
            self.API + "odd": {"license": {"spdx_id": "NOASSERTION"}},
            "https://forge.example/api/v1/repos/a/gitea": {"licenses": ["Apache-2.0", "MIT"]},
        }

    def run_step(self):
        licenses.licenses(self.paths, self.http, open_issue=True, issues=self.http.issues)
        return {k.rsplit("/", 1)[1]: e["license"] for k, e in util.read_json(self.paths.licenses, {}).items()}

    def rows(self):
        outputs.render(self.paths)
        lines = self.paths.notices.read_text().split("<!-- LICENSES_START -->")[1].splitlines()
        return {line.split("]")[0].strip("| ["): line for line in lines if line.startswith("| [")}

    def test_each_license_is_listed_and_the_unclear_ones_open_one_issue(self):
        self.assertEqual(
            self.run_step(), {"mit": "MIT", "none": "NONE", "odd": "NOASSERTION", "gitea": "Apache-2.0, MIT"}
        )
        self.run_step()
        [issue] = self.http.issues.opened
        self.assertIn("| none | https://github.com/a/none | Sin licencia |", issue["body"])
        self.assertIn("| odd | https://github.com/a/odd | Desconocida |", issue["body"])
        self.assertNotIn("a/mit", issue["body"])
        rows = self.rows()
        self.assertIn("| MIT |", rows["mit"])
        self.assertIn("| Sin licencia |", rows["none"])
        self.assertIn("4 payloads, 2 de ellos sin licencia", self.paths.notices.read_text())
        self.assertEqual(sorted(self.published_ids()), ["gitea", "mit", "none", "odd"])  # avisar no es excluir

    def test_the_issue_is_retried_and_a_new_repo_without_license_opens_another(self):
        self.http.issues.fail_next = True
        self.run_step()
        self.assertEqual(self.http.issues.opened, [])
        self.run_step()
        self.http.json_routes[self.API + "mit"] = {"license": None}  # el autor la quita
        self.run_step()
        first, second = self.http.issues.opened
        self.assertIn("(2)", first["title"])
        self.assertIn("a/mit", second["body"])
        self.assertNotIn("a/none", second["body"])

    def test_a_repo_that_cannot_be_read_keeps_its_license(self):
        self.run_step()
        for status in (404, 503):  # borrado o caído: su copia se sigue publicando con la licencia que tenía
            self.http.json_routes[self.API + "mit"] = HttpError(status, "x")
            self.assertEqual(self.run_step()["mit"], "MIT")

    def test_never_read_repo_is_unknown_if_gone_and_pending_if_down(self):
        self.http.json_routes[self.API + "mit"] = HttpError(404, "x")
        self.http.json_routes[self.API + "none"] = HttpError(503, "x")
        found = self.run_step()
        self.assertEqual((found["mit"], found.get("none")), ("NOASSERTION", None))
        self.assertNotIn("a/none", self.http.issues.opened[0]["body"])  # aún no se sabe
        self.assertIn("| Sin comprobar |", self.rows()["none"])

    def test_a_manual_license_wins(self):
        self.add_override('["github.com/a/none"]\nlicense = "GPL-3.0-or-later"')
        self.discover_with(self.orig)
        self.assertEqual(self.run_step()["none"], "GPL-3.0-or-later")

    def test_no_issue_is_opened_unless_asked(self):
        licenses.licenses(self.paths, self.http, issues=self.http.issues)
        self.assertEqual(self.http.issues.opened, [])
        self.run_step()  # y no cuenta como avisado
        self.assertEqual(len(self.http.issues.opened), 1)

    def test_the_list_says_where_each_logo_comes_from(self):
        origins = {"mit": "auto", "none": "upstream", "odd": "auto"}
        icon_state = {f"github.com/a/{name}": {"origin": origin, "key": name} for name, origin in origins.items()}
        util.write_json(self.paths.icon_state, icon_state)
        document = util.read_json(self.paths.payloads, {})
        for item in document["payloads"]:
            # El de `odd` no es el registrado: build_outputs le asignó el de su categoría. `gitea` va sin icono.
            item["icon_key"] = {"mit": "mit", "none": "none", "odd": "otro"}.get(item["id"])
        util.write_json(self.paths.payloads, document)
        logos = {name: row.rsplit("|", 2)[1].strip() for name, row in self.rows().items()}
        self.assertEqual(
            logos, {"mit": "de su repo", "none": "del mirror original", "odd": "dibujo propio", "gitea": "—"}
        )

    def test_a_forge_that_gives_no_usable_license_is_unknown(self):
        for body in (
            {},
            {"licenses": ["MIT | [x](http://evil)"]},
            {"licenses": "MIT"},
            {"licenses": []},
        ):  # Forgejo no envía el campo
            self.http.json_routes["https://forge.example/api/v1/repos/a/gitea"] = body
            self.assertEqual(self.run_step()["gitea"], "NOASSERTION")


class ReleaseChoiceTests(unittest.TestCase):
    def test_skips_drafts_and_prereleases_unless_tracked(self):
        url = gh_api("o/r")
        releases = [{"tag_name": "v3", "draft": True}, {"tag_name": "v2-beta", "prerelease": True}, {"tag_name": "v1"}]
        http = FakeHttp(json_routes={url: releases})
        self.assertEqual(sync.latest_release(http, "github.com/o/r", False)["tag_name"], "v1")
        self.assertEqual(sync.latest_release(http, "github.com/o/r", True)["tag_name"], "v2-beta")
        with self.assertRaisesRegex(LookupError, "pre-releases"):
            sync.latest_release(FakeHttp(json_routes={url: releases[:2]}), "github.com/o/r", False)

    def test_paginates_until_it_finds_a_stable_release_up_to_10_pages(self):
        nightly = [{"tag_name": f"nightly-{i}", "prerelease": True} for i in range(30)]
        routes = {f"{gh_api('o/r')}&page={page}": nightly for page in range(1, 12)}  # o un host que ignora `page`
        http = FakeHttp(json_routes=routes)
        with self.assertRaisesRegex(LookupError, "pre-releases"):
            sync.latest_release(http, "github.com/o/r", False)
        self.assertEqual(http.calls, 10)
        routes[f"{gh_api('o/r')}&page=6"] = [{"tag_name": "v1.0.0"}]
        http = FakeHttp(json_routes=routes)
        self.assertEqual(sync.latest_release(http, "github.com/o/r", False)["tag_name"], "v1.0.0")
        self.assertEqual(http.calls, 6)


class HealthTests(Workspace):
    def test_health_reports_the_failures_of_the_last_published_run(self):
        self.enterContext(
            patch.object(util, "now_utc", return_value=datetime.fromisoformat("2026-12-16T12:00:00+00:00"))
        )
        results = [{"id": "dead", "status": "failed", "reason": "404"}, {"id": "ok", "status": "updated"}]
        self.write_sync_report(publish=False, counts={"failed": 1}, results=results)
        util.write_json(self.paths.catalog, {"counts": {"total": 2, "excluded": 1}})
        util.write_json(self.paths.payloads, {"payloads": [{"id": "active"}]})
        util.write_json(self.paths.failure_state, {"dead": {"failures": 3}, "flaky": {"failures": 2}})
        self.assertFalse(outputs.health(self.paths))  # una simulación no cuenta
        self.write_sync_report(counts={"failed": 1}, results=results)
        self.assertTrue(outputs.health(self.paths))
        health = util.read_json(self.paths.health, {})
        self.assertEqual(
            (health["sources_failing_repeatedly"], health["failures"]), (1, [{"id": "dead", "reason": "404"}])
        )
        self.write_sync_report(counts={"failed": 1})
        self.assertTrue(outputs.health(self.paths))  # un cambio no espera a la semana

    def test_unchanged_health_is_rewritten_only_after_a_week(self):
        finished = "2026-12-15T12:00:00+00:00"
        self.write_sync_report(finished)
        util.write_json(self.paths.catalog, {"counts": {}})
        self.assertTrue(outputs.health(self.paths))
        for days, rewritten in ((6, False), (7, True)):
            later = datetime.fromisoformat(finished) + timedelta(days=days)
            with patch.object(util, "now_utc", return_value=later):
                self.assertEqual(outputs.health(self.paths), rewritten, days)

    def test_a_damaged_date_in_health_and_retired_is_tolerated(self):
        self.write_sync_report()
        util.write_json(self.paths.catalog, {"counts": {"total": 1, "excluded": 0}})
        util.write_json(self.paths.payloads, {"payloads": [{"filename": "kept.elf"}]})
        util.write_json(self.paths.health, {"last_check": "not-a-date", "payloads_published": 0})
        self.assertTrue(outputs.health(self.paths))
        util.write_json(self.paths.retired, {"old.elf": "not-a-date"})
        release = MemoryRelease("old.elf")
        self.assertEqual(outputs.prune(self.paths, release, apply=True), [])
        self.assertIn("old.elf", release.assets)

    def test_prune_waits_24_hours_and_a_simulation_writes_nothing(self):
        now = util.now_utc()
        util.write_json(self.paths.payloads, {"payloads": [{"filename": "kept.elf"}]})
        retired = {
            "old.elf": (now - timedelta(hours=24)).isoformat(),
            "recent.elf": (now - timedelta(hours=23)).isoformat(),
        }
        util.write_json(self.paths.retired, retired)
        with patch.object(util, "now_utc", return_value=now):
            removed = outputs.prune(self.paths, MemoryRelease("kept.elf", "old.elf", "recent.elf"), apply=False)
        self.assertEqual(removed, ["old.elf"])
        self.assertEqual(util.read_json(self.paths.retired, {}), retired)

    def test_payloads_are_listed_newest_first(self):
        sources = [{"id": i, "key": f"github.com/o/{i}", "name": i, "source": "s", "status": "active"} for i in "abc"]
        util.write_json(self.paths.catalog, {"sources": sources})
        days = {"a": "2026-01-02", "b": "2026-03-01", "c": "2026-01-02"}
        self.assertEqual([p["id"] for p in self.publish_copies(days)], ["b", "c", "a"])

    def test_render_stats_include_icon_coverage(self):
        item = dict(id="one", name="One", author="o", version="v1", last_update="2026-12-01", source="s", url="u")
        item |= dict(icon_key="k", category="Tools")
        util.write_json(self.paths.payloads, {"payloads": [item]})
        util.write_json(self.paths.catalog, {"counts": {"active": 1, "excluded": 0}})
        outputs.render(self.paths)
        self.assertIn("icon coverage: 1/1", self.paths.readmes["en"].read_text())
        self.assertIn("iconos: 1/1", self.paths.readmes["es"].read_text())


try:
    from PIL import Image
except ImportError:  # el workflow instala Pillow; en local, sin él, se saltan estos tests
    Image = None
needs_pillow = unittest.skipUnless(Image, "requiere Pillow")


def png(width, height, mode="RGB", noise=False) -> bytes:
    if noise:
        img = Image.frombytes(mode, (width, height), random.Random(1).randbytes(width * height * len(mode)))
    else:
        img = Image.new(mode, (width, height), (200, 30, 30, 0) if mode == "RGBA" else (200, 30, 30))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def decode(data: str):
    return Image.open(io.BytesIO(base64.b64decode(data.split(",", 1)[1])))


class IconChoiceTests(unittest.TestCase):
    def test_prefers_console_icon_then_logo_and_skips_foreign_art(self):
        files = (
            "docs/logo.png ps5/icon0.png Cool.png README.md assets/banner.png docs/screenshot-1.png "
            "src/ui/icons/icon_close.png node_modules/x/logo.png external/ps5-payload-sdk/samples/app/icon0.png .idea/icon.png"
        ).split()
        # icon0 es el icono de app de PS5; el resto son de otros proyectos o no son iconos
        self.assertEqual(
            icons.icon_candidates(files, "github.com/a/cool"), ["ps5/icon0.png", "docs/logo.png", "Cool.png"]
        )

    def test_page_urls_become_raw_image_urls(self):
        for url, raw in (
            (
                "https://github.com/q/k/blob/main/docs/logo.png",
                "https://raw.githubusercontent.com/q/k/main/docs/logo.png",
            ),
            ("https://codeberg.org/a/b/src/branch/main/icon.png", "https://codeberg.org/a/b/raw/branch/main/icon.png"),
            ("https://example.com/i.png", "https://example.com/i.png"),
        ):
            self.assertEqual(icons.raw_image_url(url), raw)


SVG = b'<?xml version="1.0"?>\n<!-- c -->\n<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">\n  <rect/>\n</svg>'


@needs_pillow
class IconImageTests(unittest.TestCase):
    def assert_payload_manager_icon(self, data):
        # límites de CUSTOM_REPOSITORIES.md de Payload Manager: si no se cumplen, rechaza el icons.json
        self.assertTrue(data.startswith(icons.ICON_PREFIXES))
        self.assertLessEqual(len(data), 12288)

    def test_large_photo_is_shrunk_under_the_limit(self):
        data = icons.image_to_icon(png(512, 512, noise=True))
        self.assert_payload_manager_icon(data)
        self.assertLessEqual(max(decode(data).size), 128)

    def test_transparency_stays_png(self):
        data = icons.image_to_icon(png(256, 256, "RGBA"))
        self.assertTrue(data.startswith("data:image/png;base64,"))
        self.assertEqual(decode(data).mode, "RGBA")

    def test_webp_is_converted(self):
        buf = io.BytesIO()
        Image.new("RGB", (64, 64), (0, 0, 255)).save(buf, format="WEBP")
        self.assert_payload_manager_icon(icons.image_to_icon(buf.getvalue()))

    def test_16_bit_grayscale_keeps_its_gray(self):
        img = Image.new("I;16", (64, 64))
        img.putdata([32768] * 64 * 64)  # gris medio en 16 bits: 128 en 8 bits
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        gray = decode(icons.image_to_icon(buf.getvalue())).convert("L").getpixel((32, 32))
        self.assertAlmostEqual(gray, 128, delta=2)

    def test_automatic_search_rejects_banners_and_favicons(self):
        for size in ((600, 100), (32, 32)):
            with self.assertRaises(ValueError):
                icons.image_to_icon(png(*size), strict=True)
        self.assert_payload_manager_icon(icons.image_to_icon(png(600, 100)))  # a mano sí vale

    def test_svg_is_kept_as_svg_unless_it_is_a_banner_or_has_active_content(self):
        licensed = SVG.replace(b"<!-- c -->", b"<!-- " + b"License text. " * 400 + b"-->")  # >4 KiB antes de <svg
        for raw in (SVG, licensed):
            self.assertTrue(icons.image_to_icon(raw, strict=True).startswith("data:image/svg+xml;base64,"))
        for raw, reason in (
            (SVG.replace(b"0 0 10 10", b"0 0 100 10"), "no cuadrado"),
            (b'<svg width="600" height="100"><rect/></svg>', "no cuadrado"),
            (b"<svg><rect/></svg>", "sin proporciones"),
            (b'<svg viewBox="0 0 10 10"><script>alert(1)</script></svg>', "scripts"),
            (b'<svg viewBox="0 0 10 10"><scr<!-- x -->ipt>alert(1)</script></svg>', "scripts"),  # ni con comentarios
            (b'<svg viewBox="0 0 10 10" on<!-- -->load="alert(1)"><rect/></svg>', "scripts"),
            (b'<svg viewBox="0 0 10 10"><!-- <script>x</script> --><rect/></svg>', "scripts"),
            (b'<svg xmlns:s="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><s:script>x</s:script></svg>', "scripts"),
            (b'<svg xmlns:s="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><s:foreignObject/></svg>', "scripts"),
            ('<svg viewBox="0 0 10 10"><s\u00b7x:script/></svg>'.encode(), "scripts"),  # prefijo con ·
            (b'<svg viewBox="0 0 10 10"><style>@import "https://evil.example/t.css";</style><rect/></svg>', "scripts"),
            (b'<svg viewBox="0 0 10 10"><rect fill="url(https://evil.example/p.png)"/></svg>', "scripts"),
            (b'<svg viewBox="0 0 10 10"><image href="data:image/svg+xml;base64,PHN2Zz48L3N2Zz4="/></svg>', "scripts"),
            (b'<svg viewBox="0 0 10 10"><rect onclick="&#x61;lert(1)"/></svg>', "scripts"),
        ):
            with self.subTest(raw), self.assertRaisesRegex(ValueError, reason):
                icons.image_to_icon(raw, strict=True)

    def test_svg_internal_references_and_embedded_rasters_are_accepted(self):
        for text, safe in (
            ('<svg viewBox="0 0 10 10"><rect fill="url(#g)"/></svg>', True),
            ('<svg viewBox="0 0 10 10"><rect fill="url(\'#g\')"/></svg>', True),
            ('<svg viewBox="0 0 10 10"><rect style="fill:url( \'#g\' )"/></svg>', True),
            ("<svg viewBox='0 0 10 10'><rect fill='url(\"#g\")'/></svg>", True),
            ('<svg viewBox="0 0 10 10"><image href="data:image/png;base64,iVBORw0KGgo="/></svg>', True),
            ('<svg viewBox="0 0 10 10"><image xlink:href="data:image/jpeg;base64,/9j/4A=="/></svg>', True),
            ("<svg><rect fill=\"url('https://evil.example/p.png')\"/></svg>", False),
            ('<svg><rect fill="url( //evil.example/p.png)"/></svg>', False),
            ('<svg><image href="data:text/html;base64,PGh0bWw+"/></svg>', False),
            ('<svg><image href="data:image/svg+xml,%3Csvg%3E"/></svg>', False),
            ('<svg><a href="&#106;avascript:alert(1)"><rect/></a></svg>', False),
        ):
            self.assertEqual(icons.svg_is_safe(text), safe, text)

    def test_valid_icon_checks_the_actual_bytes_not_only_the_prefix(self):
        svg, png_prefix = "data:image/svg+xml;base64,", "data:image/png;base64,"
        self.assertTrue(icons.valid_icon(icons.image_to_icon(png(64, 64))))
        for prefix, raw, valid in (
            (png_prefix, b"not a png", False),
            (svg, b"<svg><script>alert(1)</script></svg>", False),
            (svg, b"<html></html>", False),
            (svg, b'<svg viewBox="0 0 1 1"/>', True),
        ):
            self.assertEqual(icons.valid_icon(prefix + base64.b64encode(raw).decode()), valid, raw)
        self.assertFalse(icons.valid_icon(png_prefix + "@@@@"))

    def test_category_fallback_icons_are_safe_and_distinct(self):
        categories = (
            "Utilities & Tools, System & Jailbreak, Graphics & Performance, Files & Saves, Networking & Servers, "
            "Games, Loaders, Game Patches, Monitoring & Debugging"
        ).split(", ")
        drawn = [icons.category_fallback_icon(category) for category in categories]
        for data in drawn:
            self.assert_payload_manager_icon(data)
            self.assertTrue(data.startswith("data:image/svg+xml;base64,"))
        self.assertEqual(len(set(drawn)), len(categories))
        self.assertEqual(icons.category_fallback_icon("Unknown"), drawn[0])


@needs_pillow
class IconPipelineTests(Workspace):
    STALE = "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4="

    def setUp(self):
        super().setUp()
        self.add_override(
            '["github.com/m/manual"]\nicon = "https://github.com/m/manual/blob/main/docs/logo.png"\n\n'
            '["github.com/n/nopic"]\nicon = false'
        )
        self.upstream_icon = icons.image_to_icon(png(128, 128))
        self.upstream_key = sha(self.upstream_icon.encode())
        self.discover_with(
            {
                "payloads": [
                    {"name": "Cool", "source": "https://github.com/a/cool", "icon_key": self.upstream_key},
                    {"name": "Found", "source": "https://github.com/f/found"},
                    {"name": "Manual", "source": "https://github.com/m/manual"},
                    {"name": "Nopic", "source": "https://github.com/n/nopic"},
                    {"name": "Bare", "source": "https://codeberg.org/b/bare"},
                ]
            }
        )
        icon0 = {"icon0.png": png(256, 256)}
        self.repos = {
            "github.com/a/cool": icon0,
            "github.com/f/found": {
                "README.md": b"#",
                "assets/banner.png": png(900, 200),
                "assets/icon0.png": png(512, 512, "RGBA"),
            },
            "github.com/m/manual": icon0,
            "github.com/n/nopic": icon0,
            "codeberg.org/b/bare": {"src/main.c": b"int main;"},
        }

    def open_repo(self, key, _workdir):
        """Sustituye a GitRepo: los ficheros de `self.repos` y la lista de repos abiertos."""
        self.opened.append(key)
        content = self.repos[key]
        return SimpleNamespace(files={path: sha(data) for path, data in content.items()}, read=content.__getitem__)

    def broken_repo(self, key, _workdir):
        self.opened.append(key)
        raise RuntimeError("temporarily unavailable")

    def run_icons(self, upstream_ok=True, open_repo=None):
        self.opened = []
        upstream = {"icons": {self.upstream_key: self.upstream_icon, "unused": self.upstream_icon}}
        http = FakeHttp(
            json_routes={"https://raw/orig-icons.json": upstream if upstream_ok else HttpError(503, "x")},
            files={"https://raw.githubusercontent.com/m/manual/main/docs/logo.png": png(300, 300, noise=True)},
        )
        return icons.icons(self.paths, http, open_repo=open_repo or self.open_repo)

    def icon_state(self, key=None):
        state = util.read_json(self.paths.icon_state, {})
        return state[key] if key else state

    def hosted(self):
        return json.loads(self.paths.icons.read_text())["icons"]

    def publish(self):
        ids = [s["id"] for s in self.catalog().values() if s["status"] == "active"]
        return {p["id"]: p for p in self.publish_copies(dict.fromkeys(ids, "2026-12-01"))}, self.hosted()

    def test_icons_are_hosted_here_and_found_in_each_repo(self):
        counts = self.run_icons()
        self.assertEqual(
            counts, {"with_icon": 4, "without_icon": 1, "upstream": 1, "auto": 1, "manual": 1, "fallback": 1}
        )
        by_id, hosted = self.publish()
        self.assertEqual(json.loads(self.paths.payloads.read_text())["icons_url"], "icons.json")
        # El icono del original se copia tal cual y conserva su clave (caché de Payload Manager).
        self.assertEqual(by_id["cool"]["icon_key"], self.upstream_key)
        self.assertEqual(hosted[self.upstream_key], self.upstream_icon)
        self.assertNotIn("github.com/a/cool", self.opened)  # con icono del original no se busca
        # Sin icono en el original: el del repo del payload, no su banner.
        self.assertEqual(decode(hosted[by_id["found"]["icon_key"]]).size, (128, 128))
        self.assertEqual(self.icon_state("github.com/f/found")["path"], "assets/icon0.png")
        # overrides.toml gana a lo que haya en el repo; `icon = false` lo quita.
        self.assertEqual(self.icon_state("github.com/m/manual")["origin"], "manual")
        self.assertNotIn("icon_key", by_id["nopic"])
        self.assertEqual(self.icon_state("codeberg.org/b/bare")["origin"], "fallback")
        self.assertIn("icon_key", by_id["bare"])
        # icons.json solo lleva lo que el catálogo usa y cumple los límites.
        self.assertEqual(set(hosted), {p["icon_key"] for p in by_id.values() if "icon_key" in p})
        self.assertTrue(all(icons.valid_icon(v) for v in hosted.values()))

    def test_repos_are_not_reopened_within_a_week_and_upstream_outage_keeps_copies(self):
        self.run_icons()
        first = self.icon_state()
        self.run_icons(upstream_ok=False)
        self.assertEqual(self.opened, [])
        self.assertEqual(self.icon_state(), first)
        self.assertIn(self.upstream_key, self.hosted())

    def test_recheck_after_a_week_picks_up_a_new_logo(self):
        self.run_icons()
        self.repos["codeberg.org/b/bare"]["logo.png"] = png(200, 200)
        for days, reopened in ((6, False), (7, True)):
            checked = (util.now_utc().date() - timedelta(days=days)).isoformat()
            util.write_json(self.paths.icon_checks, dict.fromkeys(util.read_json(self.paths.icon_checks, {}), checked))
            self.run_icons()
            self.assertEqual("codeberg.org/b/bare" in self.opened, reopened, days)
        self.assertEqual(self.icon_state("codeberg.org/b/bare")["path"], "logo.png")

    def make_fallback_stale(self):
        """Deja a «bare» con un icono de categoría de una versión anterior del dibujo; devuelve el actual."""
        self.run_icons()
        state = self.icon_state()
        current = state["codeberg.org/b/bare"]
        state["codeberg.org/b/bare"] = {**current, "key": sha(self.STALE.encode())}
        util.write_json(self.paths.icon_state, state)
        util.write_json(self.paths.icons, {"icons": {**self.hosted(), sha(self.STALE.encode()): self.STALE}})
        return current

    def test_category_icons_follow_the_current_drawing_without_reopening_repos(self):
        current = self.make_fallback_stale()  # aún dentro de la semana sin revisar el repo
        self.run_icons()
        self.assertEqual(self.opened, [])
        self.assertEqual(self.icon_state("codeberg.org/b/bare"), current)
        self.assertNotIn(sha(self.STALE.encode()), self.hosted())

    def test_category_icon_is_redrawn_when_its_repo_lookup_fails(self):
        current = self.make_fallback_stale()
        util.write_json(self.paths.icon_checks, {})  # toca revisar el repo, y falla
        self.run_icons(open_repo=self.broken_repo)
        self.assertEqual(self.icon_state("codeberg.org/b/bare"), current)
        self.run_icons(open_repo=self.broken_repo)  # el fallo también espera una semana
        self.assertEqual(self.opened, [])

    def test_a_repo_icon_dropped_because_it_was_not_published_is_searched_again(self):
        # «found» no se publica en esta ejecución (p. ej. falla su primera sync):
        # build_outputs deja icons.json solo con lo publicado y su logo desaparece.
        self.run_icons()
        found = self.icon_state("github.com/f/found")
        self.assertEqual(found["origin"], "auto")
        util.write_json(self.paths.state, {})
        outputs.build_outputs(self.paths)
        self.assertNotIn(found["key"], self.hosted())
        # El mismo día no se vuelve a abrir el repo y su estado no cambia; si se publica
        # entre tanto, sale con el icono de su categoría, nunca sin icono.
        self.run_icons()
        self.assertEqual(self.opened, [])
        self.assertEqual(self.icon_state("github.com/f/found"), found)
        by_id, hosted = self.publish()
        self.assertEqual(by_id["found"]["icon_key"], sha(icons.category_fallback_icon(DEFAULT_CATEGORY).encode()))
        self.assertIn(by_id["found"]["icon_key"], hosted)
        # Otro día, dentro de la semana sin revisar repos, se vuelve a obtener de su repo.
        checks = util.read_json(self.paths.icon_checks, {})
        util.write_json(self.paths.icon_checks, {**checks, "github.com/f/found": "2000-01-01"})
        with patch.object(icons, "ICON_RECHECK_DAYS", 10**6):
            self.run_icons()
        self.assertEqual(self.opened, ["github.com/f/found"])
        self.assertEqual(self.icon_state("github.com/f/found"), found)
        self.assertIn(found["key"], self.hosted())


class VariantTests(Workspace):
    """Un repo con dos payloads en la misma release (`host/owner/repo#variante`) publica los dos."""

    def test_two_payloads_of_the_same_repo_are_published(self):
        self.paths.additional.write_text('["https://github.com/A/Tool", "https://github.com/A/Tool#debug"]')
        self.add_override('["github.com/a/tool"]\nid = "tool"\nname = "Tool"\nasset_pattern = \'^tool\\.elf$\'')
        self.add_override(
            '["github.com/a/tool#debug"]\nid = "tool-debug"\nname = "Tool debug"\nasset_pattern = \'^tool-debug\\.elf$\''
        )
        self.discover_with(EMPTY)
        http = FakeHttp()
        files = [("tool.elf", b"normal"), ("tool-debug.elf", b"debug")]
        http.add_release(gh_api("a/tool"), "v1", files)
        run_sync(self.paths, http)
        opened = []

        def open_repo(key, workdir):
            opened.append(key)
            raise RuntimeError("sin red")

        icons.icons(self.paths, http, open_repo=open_repo)
        payloads = {p["id"]: p for p in outputs.build_outputs(self.paths)["payloads"]}
        self.assertEqual(
            {i: (p["checksum"], p["source"]) for i, p in payloads.items()},
            {
                "tool": (sha(b"normal"), "https://github.com/A/Tool/releases"),
                "tool-debug": (sha(b"debug"), "https://github.com/A/Tool/releases"),
            },
        )
        self.assertEqual(opened, ["github.com/a/tool"] * 2)  # el icono se busca en el repo, sin la variante

    def test_a_variant_counts_as_hosted_in_its_repo(self):
        # Con el mismo binario se queda la del repo que lo aloja, aunque otra la sigan más catálogos.
        variant = {"id": "debug", "key": "github.com/a/tool#debug", "status": "active", "seen_in": ["manual"]}
        copy = {"id": "copy", "key": "github.com/z/copy", "status": "active", "seen_in": ["original", "atlas"]}
        record = {"checksum": "x", "source_direct": "https://github.com/a/tool/releases/download/v1/tool-debug.elf"}
        selection = published.select([variant, copy], {"debug": record, "copy": record})
        self.assertEqual(selection.duplicates, {"copy": "debug"})


VICE_DL = "https://github.com/HSgod/ViceTuner/releases/download"
OLD_VICE = f"{VICE_DL}/v2.3.0/ViceTuner_v2.3.0.elf"


class PublishedSetTests(Workspace):
    """Un binario repetido se publica una vez y no entra en un bucle de subir y borrar."""

    def setUp(self):
        super().setUp()
        self.repos = ["hsgod/vicetuner", "hsgod/old-name"]
        self.discover_with(
            {"payloads": [{"name": name.split("/")[1], "source": f"https://github.com/{name}"} for name in self.repos]}
        )
        self.release = MemoryRelease()

    def http(self, version="v2.3.0", data=b"\x7fELF-vice"):
        # GitHub redirige el repo viejo al nuevo: todas las fuentes ven la misma release
        http = FakeHttp()
        for repo in self.repos:
            http.add_release(gh_api(repo), version, [(f"ViceTuner_{version}.elf", data)], VICE_DL)
        http.release = self.release
        return http

    def kept_changes_binary(self):
        """Solo la fuente que se queda saca un binario nuevo: las demás dejan de ser duplicados."""
        http = self.http()
        http.add_release(gh_api("hsgod/vicetuner"), "v2.4.0", [("ViceTuner_v2.4.0.elf", b"\x7fELF-vice-2")])
        return http

    def run_cycle(self, http):
        report = run_sync(self.paths, http)
        outputs.prune(self.paths, self.release, apply=True, grace_hours=0)
        return report

    def published_files(self):
        return {p["id"]: p["filename"] for p in json.loads(self.paths.payloads.read_text())["payloads"]}

    def assert_all_published_are_hosted(self, ids):
        self.assertEqual(sorted(self.published_files()), ids)
        for filename in self.published_files().values():
            self.assertIn(filename, self.release.assets)

    def test_duplicate_binary_keeps_the_repo_that_hosts_it(self):
        sources = [
            {"id": "old", "key": "github.com/a/old", "status": "active", "seen_in": ["original", "atlas"]},
            {"id": "new", "key": "github.com/a/new", "status": "active", "seen_in": ["atlas"]},
        ]
        copy = {"checksum": "x", "source_direct": "https://github.com/a/new/releases/download/v1/a.elf"}
        self.assertEqual(published.select(sources, {"old": copy, "new": copy}).duplicates, {"old": "new"})

    def test_the_duplicate_is_not_uploaded_again_after_prune_deletes_it(self):
        self.run_cycle(self.http())  # 1ª vez: las dos son nuevas y se descargan en paralelo
        self.assertEqual(self.release.deleted, ["old-name_v2.3.0.elf"])
        self.assertEqual(self.published_ids(), ["vicetuner"])
        self.assertEqual(self.paths.sums.read_text().count("\n"), 1)
        uploads = list(self.release.uploads)
        for _ in range(3):
            self.assertEqual(self.run_cycle(self.http())["counts"]["unchanged"], 2)
        self.assertEqual(self.release.uploads, uploads)
        self.assertEqual(sorted(self.release.assets), ["vicetuner_v2.3.0.elf"])

    def test_a_new_version_of_the_same_binary_uploads_once(self):
        self.run_cycle(self.http())
        before = len(self.release.uploads)
        for _ in range(2):
            self.run_cycle(self.http("v2.4.0", b"\x7fELF-vice-2"))
        # Las dos fuentes ven la versión nueva en la misma ejecución: como mucho se
        # sube una vez la copia repetida, y luego nunca más.
        self.assertLessEqual(len(self.release.uploads) - before, 2)
        self.assertEqual(sorted(self.release.assets), ["vicetuner_v2.4.0.elf"])

    def test_a_dropped_duplicate_is_uploaded_when_the_kept_source_changes_binary(self):
        self.run_cycle(self.http())
        self.assertNotIn("old-name_v2.3.0.elf", self.release.assets)  # prune ya lo borró
        run_sync(self.paths, self.kept_changes_binary())
        self.assert_all_published_are_hosted(["old-name", "vicetuner"])

    def test_with_only_the_dropped_duplicate_is_still_uploaded_before_publishing(self):
        self.run_cycle(self.http())
        run_sync(self.paths, self.kept_changes_binary(), only="vicetuner")
        self.assert_all_published_are_hosted(["old-name", "vicetuner"])

    def test_a_dropped_duplicate_that_cannot_be_uploaded_is_not_published(self):
        self.run_cycle(self.http())
        http = self.kept_changes_binary()
        del http.files[OLD_VICE]  # la descarga del antiguo duplicado falla
        run_sync(self.paths, http)
        self.assertEqual(self.published_files(), {"vicetuner": "vicetuner_v2.4.0.elf"})
        self.assertIn("vicetuner_v2.4.0.elf", self.release.assets)
        run_sync(self.paths, self.kept_changes_binary())  # en la siguiente, si ya se puede, se publica
        self.assert_all_published_are_hosted(["old-name", "vicetuner"])

    def lose_hosted_file_and_upstream(self):
        self.run_cycle(self.http())
        self.release.assets.pop("vicetuner_v2.3.0.elf")  # alguien lo borra a mano de la Release
        http = self.http()
        http.files.clear()  # y la descarga falla
        return http

    def test_a_published_payload_keeps_its_copy_when_its_file_is_gone_and_upstream_fails(self):
        run_sync(self.paths, self.lose_hosted_file_and_upstream())
        self.assertIn("vicetuner", util.read_json(self.paths.state, {}))
        self.assertEqual(list(self.published_files()), ["vicetuner"])

    def test_without_a_previous_catalog_nothing_is_forgotten(self):
        http = self.lose_hosted_file_and_upstream()
        self.paths.payloads.unlink()  # no se sabe qué estaba publicado
        sync.sync(self.paths, http, publish=True, release=self.release, issues=http.issues)
        self.assertIn("vicetuner", util.read_json(self.paths.state, {}))

    def test_forgetting_one_duplicate_rechecks_the_next_one_of_the_group(self):
        catalog = util.read_json(self.paths.catalog, {})
        old_name = next(slot for slot in catalog["sources"] if slot["id"] == "old-name")
        third = {**old_name, "id": "older-name", "key": "github.com/hsgod/older-name", "name": "older"}
        catalog["sources"].append({**third, "source": "https://github.com/hsgod/older-name/releases"})
        util.write_json(self.paths.catalog, catalog)
        self.repos.append("hsgod/older-name")
        self.run_cycle(self.http())
        self.assertEqual(sorted(self.release.deleted), ["old-name_v2.3.0.elf", "older-name_v2.3.0.elf"])
        http = self.kept_changes_binary()
        del http.files[OLD_VICE]
        run_sync(self.paths, http)
        self.assert_all_published_are_hosted(["vicetuner"])

    def test_a_changed_listing_of_the_same_binary_is_not_uploaded(self):
        self.run_cycle(self.http())
        uploads = list(self.release.uploads)
        http = self.http()
        # El repo viejo vuelve a listar el mismo fichero con otro id (p. ej. el autor lo re-sube).
        http.json_routes[gh_api("hsgod/old-name")][0]["assets"][0]["id"] = 99
        self.assertEqual(self.run_cycle(http)["counts"]["updated"], 1)
        self.assertEqual(self.release.uploads, uploads)

    def test_the_issue_of_a_failing_duplicate_does_not_say_it_is_published(self):
        self.run_cycle(self.http())
        http = self.http()
        http.json_routes[gh_api("hsgod/old-name")] = HttpError(404, "old-name")
        for _ in range(3):
            run_sync(self.paths, http)
        [issue] = http.issues.opened
        self.assertIn("old-name", issue["title"])
        self.assertIn("todavía no tiene ninguna copia publicada", issue["body"])

    def test_the_duplicate_is_published_when_the_kept_source_goes_away(self):
        self.run_cycle(self.http())
        self.edit_slot("vicetuner", status="excluded")
        self.run_cycle(self.http())
        self.assertEqual(self.published_ids(), ["old-name"])
        self.assertIn("old-name_v2.3.0.elf", self.release.assets)


class GitHubApiHttp(Http):
    """La API de GitHub de la Release del mirror y de las issues, por URL."""

    def __init__(self, release_exists=True, assets=0):
        super().__init__(token="test-token")
        self.release_exists = release_exists
        self.assets = {f"a{i}.elf": {"id": i, "name": f"a{i}.elf", "size": 1} for i in range(assets)}
        self.log: list[tuple[str, str]] = []
        self.upload_timeouts: list[int] = []
        self.bodies: list[dict] = []
        self.issue_error = self.tag_error = self.comment_error = None
        self.open_issues: list[dict] = []

    def get_json(self, url, use_cache=True):
        self.log.append(("GET", url))
        if url.endswith(f"/releases/tags/{RELEASE_TAG}"):
            if self.tag_error:
                raise self.tag_error
            if not self.release_exists:
                raise HttpError(404, url)
            return {"id": 1}
        if "/issues?" in url:
            return self.open_issues
        query = dict(p.split("=") for p in url.split("?", 1)[1].split("&"))
        size, page = int(query["per_page"]), int(query["page"])
        return list(self.assets.values())[(page - 1) * size : page * size]

    def request(self, method, url, data=None, headers=None, timeout=60):
        self.log.append((method, url))
        if isinstance(data, Path):
            self.upload_timeouts.append(timeout)
            payload = data.read_bytes()
            name = url.split("name=", 1)[1]
            digest = "sha256:" + sha(payload if name != "tampered.elf" else b"other")
            asset = {"id": 7, "name": name.replace("renamed", "other"), "size": len(payload) - (name == "short.elf")}
            return 201, {}, json.dumps(asset | {"digest": digest}).encode()
        if data:
            self.bodies.append(json.loads(data))
        if url.endswith("/issues") and self.issue_error:
            raise self.issue_error
        if url.endswith("/comments") and self.comment_error:
            raise self.comment_error
        return 201, {}, b'{"id": 1}'


class GitHubAdapterTests(unittest.TestCase):
    def test_load_creates_the_release_only_when_asked(self):
        http = GitHubApiHttp(release_exists=False)
        self.assertFalse(github.MirrorRelease(http).load(create=False))
        self.assertNotIn("POST", [m for m, _ in http.log])
        release = github.MirrorRelease(http)
        self.assertTrue(release.load(create=True))
        self.assertEqual((release.assets, http.bodies[-1]["tag_name"]), ({}, RELEASE_TAG))
        http.tag_error = HttpError(502, "x")  # no poder leerla no es que no exista
        with self.assertRaises(HttpError):
            github.MirrorRelease(http).load(create=True)
        self.assertEqual([m for m, _ in http.log].count("POST"), 1)

    def test_load_reads_every_page_of_assets_and_delete_goes_by_name(self):
        http = GitHubApiHttp(assets=github.ASSETS_PAGE + 5)
        release = github.MirrorRelease(http)
        release.load()
        self.assertEqual(len(release.assets), github.ASSETS_PAGE + 5)
        release.delete("a1.elf")
        self.assertEqual((len(release.assets), "a1.elf" in release.assets), (github.ASSETS_PAGE + 4, False))
        self.assertEqual(http.log[-1], ("DELETE", f"https://api.github.com/repos/{REPO}/releases/assets/1"))

    def test_upload_checks_name_size_and_digest(self):
        http = GitHubApiHttp()
        release = github.MirrorRelease(http)
        release.load()
        path = tmpdir(self) / "p.elf"
        path.write_bytes(b"\x7fELF")
        release.upload(path, "p.elf", sha(b"\x7fELF"))
        self.assertTrue(release.has("p.elf", 4, sha(b"\x7fELF")))
        self.assertFalse(release.has("p.elf", 4, sha(b"other")))
        for name in ("tampered.elf", "short.elf", "renamed.elf"):
            with self.subTest(name), self.assertRaises(ValueError):
                release.upload(path, name, sha(b"\x7fELF"))
        self.assertIn(("POST", "https://uploads.github.com/repos/" + REPO + "/releases/1/assets?name=p.elf"), http.log)
        self.assertEqual(set(http.upload_timeouts), {600})  # un binario grande tarda más que una llamada a la API

    def test_a_half_uploaded_or_different_file_is_not_taken_as_present(self):
        http = GitHubApiHttp(assets=2)
        http.assets["a1.elf"]["state"] = "starter"  # subida interrumpida
        release = github.MirrorRelease(http)
        release.load()
        self.assertTrue(release.has("a0.elf", 1, sha(b"x")))  # sin digest, basta el tamaño
        self.assertFalse(release.has("a0.elf", 2, sha(b"x")))
        self.assertFalse(release.has("a1.elf", 1, sha(b"x")))

    def test_prune_reads_the_release_and_never_creates_it(self):
        paths = Paths(tmpdir(self))
        util.write_json(paths.payloads, {"payloads": [{"filename": "a0.elf"}]})
        self.assertEqual(outputs.prune(paths, github.MirrorRelease(GitHubApiHttp(assets=2)), False, 0), ["a1.elf"])
        http = GitHubApiHttp(release_exists=False)
        self.assertEqual(outputs.prune(paths, github.MirrorRelease(http), apply=True), [])
        self.assertNotIn("POST", [m for m, _ in http.log])

    def test_an_issue_that_cannot_be_opened_returns_false(self):
        http = GitHubApiHttp()
        self.assertTrue(github.Issues(http).open("t", "b"))
        self.assertEqual(http.bodies, [{"title": "t", "body": "b"}])
        http.issue_error = HttpError(403, "x", "issues permission required")
        self.assertFalse(github.Issues(http).open("t", "b"))

    def test_new_notices_go_to_the_open_issue_and_are_never_lost(self):
        api = f"https://api.github.com/repos/{REPO}/issues"
        http = GitHubApiHttp()
        http.open_issues = [{"number": 4, "title": "otra"}]
        self.assertTrue(github.Issues(http).add("t", "b"))  # ninguna con ese título: se abre
        self.assertEqual((http.log[-1], http.bodies[-1]), (("POST", api), {"title": "t", "body": "b"}))
        http.open_issues.append({"number": 5, "title": "t"})
        self.assertTrue(github.Issues(http).add("t", "b2"))
        self.assertEqual((http.log[-1], http.bodies[-1]), (("POST", f"{api}/5/comments"), {"body": "b2"}))
        self.assertIn("creator=github-actions%5Bbot%5D", http.log[-2][1])  # no la de un tercero con el mismo título
        http.comment_error = HttpError(403, "x", "locked")  # si no se puede comentar, se abre otra
        self.assertTrue(github.Issues(http).add("t", "b3"))
        self.assertEqual((http.log[-1], http.bodies[-1]), (("POST", api), {"title": "t", "body": "b3"}))


class ZipGuardTests(unittest.TestCase):
    def extract(self, members, wanted=None):
        tmp = tmpdir(self)
        (tmp / "a.zip").write_bytes(make_zip(members))
        name = sync.extract_from_zip(tmp / "a.zip", wanted, tmp / "out")
        return name, (tmp / "out").read_bytes()

    def test_extracts_the_only_elf_or_the_named_file(self):
        self.assertEqual(self.extract({"dir/p.elf": b"\x7fELF", "readme.txt": b"hi"}), ("dir/p.elf", b"\x7fELF"))
        self.assertEqual(self.extract({"a.elf": b"a", "b.elf": b"b"}, "b.elf"), ("b.elf", b"b"))

    def test_rejects_ambiguous_or_oversized_archives(self):
        for limits, members, message in (
            ({}, {"a.elf": b"a", "b.elf": b"b"}, "único payload"),
            ({}, {"readme.txt": b"hi"}, "único payload"),
            ({"MAX_ZIP_MEMBERS": 2}, {f"{i}.txt": b"" for i in range(3)}, "demasiados"),
            ({"MAX_ZIP_TOTAL": 10}, {"p.elf": b"x" * 11}, "en total"),
            ({"MAX_ZIP_RATIO": 10}, {"p.elf": b"\0" * 200000}, "zip bomb"),
        ):
            with self.subTest(message), patch.dict(vars(sync), limits), self.assertRaisesRegex(ValueError, message):
                self.extract(members)


@unittest.skipUnless(shutil.which("git"), "necesita git")
class CommitGeneratedTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir(self)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | {
            "PATH": os.pathsep.join([os.path.dirname(sys.executable), os.environ.get("PATH", "")]),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "RUNNER_TEMP": str(self.tmp),
        }

    def run_in(self, cwd, *args):
        subprocess.run(args, cwd=cwd, check=True, capture_output=True, env=self.env)

    def test_a_readme_edit_pushed_while_the_mirror_runs_is_kept(self):
        tmp = self.tmp
        seed, runner, human = tmp / "seed", tmp / "runner", tmp / "human"
        ignore = shutil.ignore_patterns(".git", "__pycache__", ".venv", ".cache", "build", ".ruff_cache")
        shutil.copytree(REPO_ROOT, seed, ignore=ignore)
        self.run_in(tmp, "git", "init", "-q", "--bare", "-b", "main", "origin.git")
        self.run_in(seed, "git", "init", "-q", "-b", "main")
        self.run_in(seed, "git", "add", "-A")
        self.run_in(seed, "git", "-c", "user.name=s", "-c", "user.email=s@x", "commit", "-qm", "seed")
        self.run_in(seed, "git", "push", "-q", tmp / "origin.git", "main")
        for clone in (runner, human):
            self.run_in(tmp, "git", "clone", "-q", "origin.git", clone)
        readme = human / "README.md"
        readme.write_text("Prosa nueva.\n" + readme.read_text())
        notices = human / "THIRD-PARTY-NOTICES.md"
        notices.write_text("Aviso nuevo.\n" + notices.read_text())
        self.run_in(human, "git", "-c", "user.name=h", "-c", "user.email=h@x", "commit", "-qam", "prosa")
        self.run_in(human, "git", "push", "-q", "origin", "main")
        health = json.loads((runner / "mirror-health.json").read_text())
        (runner / "mirror-health.json").write_text(json.dumps(health | {"last_check": "2099-01-01T00:00:00+00:00"}))
        catalog = json.loads((runner / "payloads.json").read_text())
        gone = f"**{catalog['payloads'].pop(0)['name']}**"
        (runner / "payloads.json").write_text(json.dumps(catalog))
        self.run_in(runner, sys.executable, "scripts/mirror.py", "render")
        self.assertIn(gone, readme.read_text())
        self.run_in(runner, "bash", "scripts/commit-generated.sh", "Actualiza")
        self.run_in(tmp, "git", "clone", "-q", "origin.git", "final")
        final = (tmp / "final" / "README.md").read_text()
        self.assertTrue(final.startswith("Prosa nueva.\n"))
        self.assertNotIn(gone, final)
        notices = (tmp / "final" / "THIRD-PARTY-NOTICES.md").read_text()
        self.assertTrue(notices.startswith("Aviso nuevo.\n"))
        self.assertNotIn("[" + gone.strip("*") + "](", notices)
        self.assertIn("2099-01-01", (tmp / "final" / "mirror-health.json").read_text())


if __name__ == "__main__":
    unittest.main()
