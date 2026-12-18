"""Tests sin red: un cliente HTTP falso sirve los repos de origen, y la Release del
mirror y las issues son adaptadores en memoria (los de GitHub se prueban aparte)."""

import base64
import hashlib
import http.server
import io
import json
import random
import shutil
import ssl
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from mirror import discover, github, icons, outputs, published, slots, sync, util
from mirror.__main__ import main as mirror_main
from mirror.http import Http, HttpError
from mirror.paths import DEFAULT_CATEGORY, MAX_DOWNLOAD, RELEASE_TAG, REPO, Paths

# Las pruebas provocan avisos a propósito: sin el prefijo "::warning::" el CI no los
# convierte en anotaciones, que quedan para avisos reales.
_log = util.log
util.log = lambda *parts: _log(*(str(p).replace("::warning::", "aviso: ") for p in parts))

REPO_ROOT = Path(__file__).resolve().parents[1]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class MemoryRelease:
    """La Release del mirror en memoria: el otro adaptador de `github.MirrorRelease`."""

    def __init__(self):
        self.exists = False
        self.assets: dict[str, dict] = {}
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

    def __init__(self, fail_next=False):
        self.opened: list[dict] = []
        self.fail_next = fail_next

    def open(self, title, body):
        if self.fail_next:
            self.fail_next = False
            return False
        self.opened.append({"title": title, "body": body})
        return True


class FakeHttp(Http):
    """Sirve JSON y ficheros de los repos de origen desde diccionarios. La Release
    del mirror y las issues van aparte, en memoria (`release`, `issues`)."""

    def __init__(self, json_routes=None, text_routes=None, files=None):
        super().__init__(token="test-token")
        self.json_routes = json_routes or {}
        self.text_routes = text_routes or {}
        self.files = files or {}
        self.release = MemoryRelease()
        self.issues = MemoryIssues()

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


def run_sync(paths, http, publish, only=None):
    """Lo que hace `mirror.py sync`: sync y, al publicar, payloads.json."""
    report = sync.sync(paths, http, publish=publish, only=only, release=http.release, issues=http.issues)
    if publish:
        outputs.build_outputs(paths)
    return report


def run_prune(paths, http, **kw):
    return outputs.prune(paths, http.release, **kw)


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


class HttpClientTests(unittest.TestCase):
    def test_non_retryable_http_error_keeps_response_body(self):
        url = "https://api.github.com/repos/example/repo"
        error = urllib.error.HTTPError(url, 404, "Not Found", {}, io.BytesIO(b"private repository"))
        with patch("mirror.http.urllib.request.urlopen", side_effect=error):
            with self.assertRaises(HttpError) as raised:
                Http(attempts=2).request("GET", url)
        self.assertIn("private repository", str(raised.exception))

    def test_429_honors_retry_after_and_retries(self):
        url = "https://api.github.com/repos/example/repo"
        rate_limit = urllib.error.HTTPError(
            url, 429, "Too Many Requests", {"Retry-After": "7"}, io.BytesIO(b"slow down")
        )
        with (
            patch("mirror.http.urllib.request.urlopen", side_effect=[rate_limit, FakeResponse()]) as open_url,
            patch("mirror.http.time.sleep") as sleep,
            patch("mirror.http.random.uniform", return_value=0),
        ):
            http = Http(attempts=2)
            status, _headers, body = http.request("GET", url)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"ok": True})
        self.assertEqual(open_url.call_count, 2)
        sleep.assert_called_once_with(7.0)

    def test_long_retry_after_is_not_violated_or_retried_early(self):
        url = "https://api.github.com/repos/example/repo"
        rate_limit = urllib.error.HTTPError(
            url, 429, "Too Many Requests", {"Retry-After": "300"}, io.BytesIO(b"slow down")
        )
        with (
            patch("mirror.http.urllib.request.urlopen", side_effect=rate_limit) as open_url,
            patch("mirror.http.time.sleep") as sleep,
        ):
            http = Http(attempts=3)
            with self.assertRaises(HttpError):
                http.request("GET", url)
        self.assertEqual(open_url.call_count, 1)
        sleep.assert_not_called()

    def test_github_403_rate_limit_headers_are_detected(self):
        error = HttpError(
            403, "https://api.github.com/", headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "2000000000"}
        )
        self.assertTrue(error.rate_limited())

    def test_rate_limit_headers_are_read_in_any_case(self):
        # Un proxy puede reescribir la grafía (Go entrega `X-Ratelimit-Reset`).
        url = "https://api.github.com/repos/example/repo"
        headers = {"X-Ratelimit-Remaining": "0", "X-Ratelimit-Reset": str(int(time.time()) + 30)}
        limited = urllib.error.HTTPError(url, 403, "Forbidden", headers, io.BytesIO(b"forbidden"))
        with (
            patch("mirror.http.urllib.request.urlopen", side_effect=[limited, FakeResponse()]),
            patch("mirror.http.time.sleep") as sleep,
            patch("mirror.http.random.uniform", return_value=0),
        ):
            status, _headers, _body = Http(attempts=2).request("GET", url)
        self.assertEqual(status, 200)
        self.assertGreater(sleep.call_args.args[0], 20)

    def test_etag_is_sent_back_and_304_returns_the_cached_body(self):
        url = "https://api.github.com/repos/example/repo/releases"
        for spelling in ("ETag", "etag"):
            with self.subTest(spelling):
                first = FakeResponse(b'[{"tag_name": "v1"}]', {spelling: '"abc"'})
                not_modified = urllib.error.HTTPError(url, 304, "Not Modified", {}, io.BytesIO(b""))
                with patch("mirror.http.urllib.request.urlopen", side_effect=[first, not_modified]) as open_url:
                    http = Http(attempts=1)
                    self.assertEqual(http.get_json(url), [{"tag_name": "v1"}])
                    self.assertEqual(http.get_json(url), [{"tag_name": "v1"}])
                self.assertEqual(open_url.call_args.args[0].get_header("If-none-match"), '"abc"')

    def test_the_token_only_goes_to_the_github_api(self):
        sent = {}

        def capture(request, timeout):
            sent[request.full_url] = request.get_header("Authorization")
            return FakeResponse()

        http = Http(token="SECRET", attempts=1)
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        with patch("mirror.http.urllib.request.urlopen", side_effect=capture):
            for url in (
                "https://api.github.com/repos/o/r/releases",
                "https://uploads.github.com/repos/o/r/releases/1/assets",
                "https://codeberg.org/api/v1/repos/o/r/releases",
                "https://raw.githubusercontent.com/o/r/main/catalog.json",
            ):
                http.request("GET", url)
            http.download("https://github.com/o/r/releases/download/v1/p.elf", tmp / "p")
        self.assertEqual(
            [url.split("/")[2] for url, auth in sent.items() if auth], ["api.github.com", "uploads.github.com"]
        )

    def test_redirect_to_another_host_does_not_forward_authorization(self):
        seen = {}

        class Target(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen["headers"] = dict(self.headers)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, *_args):
                pass

        class Redirect(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", f"http://localhost:{target.server_address[1]}/x")
                self.end_headers()

            def log_message(self, *_args):
                pass

        http_ = Http()
        target = http.server.HTTPServer(("127.0.0.1", 0), Target)
        redirect = http.server.HTTPServer(("127.0.0.1", 0), Redirect)
        for server in (target, redirect):
            threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{redirect.server_address[1]}/y"
            status, _headers, body = http_.request("GET", url, headers={"Authorization": "Bearer SECRET"})
        finally:
            target.shutdown()
            redirect.shutdown()
        self.assertEqual((status, body), (200, b"ok"))
        self.assertNotIn("Authorization", seen["headers"])

    def test_a_file_is_uploaded_as_a_stream_not_a_bytes_buffer(self):
        payload = b"large binary content"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "payload.elf"
            path.write_bytes(payload)

            def capture(request, timeout):
                self.assertEqual(timeout, 600)
                self.assertFalse(isinstance(request.data, bytes))
                self.assertEqual(request.get_header("Content-length"), str(len(payload)))
                self.assertEqual(request.data.read(), payload)
                return FakeResponse(b"uploaded")

            with patch("mirror.http.urllib.request.urlopen", side_effect=capture):
                http = Http(attempts=1)
                status, _headers, body = http.request("POST", "https://uploads.github.com/upload", path, timeout=600)
        self.assertEqual(status, 200)
        self.assertEqual(body, b"uploaded")
        self.assertEqual(http.calls, 1)


def gh_release(tag, assets, prerelease=False):
    return {
        "tag_name": tag,
        "published_at": "2026-12-01T10:00:00Z",
        "prerelease": prerelease,
        "draft": False,
        "assets": [
            {
                "id": i + 1,
                "name": n,
                "size": len(d),
                "updated_at": "2026-12-01T10:00:00Z",
                "digest": "sha256:" + sha(d),
                "browser_download_url": f"https://dl.example/{tag}/{n}",
            }
            for i, (n, d) in enumerate(assets)
        ],
    }


class Workspace(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "sources" / "manual").mkdir(parents=True)
        for readme in ("README.md", "README.es.md"):
            shutil.copy(REPO_ROOT / readme, self.tmp / readme)
        (self.tmp / "sources" / "manual" / "additional.json").write_text("[]")
        (self.tmp / "sources" / "upstreams.toml").write_text(
            '[[upstream]]\nname = "orig"\nlabel = "original"\ncatalog = "https://raw/orig.json"\n'
            'priority = 1\nids_are_stable = true\nicons = "https://raw/orig-icons.json"\n\n'
            '[[upstream]]\nname = "atlas"\nlabel = "atlas"\ncatalog = "https://raw/atlas.json"\n'
            'hints = "https://raw/atlas.toml"\npriority = 3\nids_are_stable = true\n'
        )
        (self.tmp / "sources" / "manual" / "overrides.toml").write_text(
            '["github.com/bad/pirate"]\nskip = true\nreason = "piratería"\n'
        )
        self.paths = Paths(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def catalog(self):
        return {s["key"]: s for s in json.loads(self.paths.catalog.read_text())["sources"]}

    def discover_with(self, orig):
        discover.discover(
            self.paths,
            FakeHttp(json_routes={"https://raw/orig.json": orig, "https://raw/atlas.json": {"payloads": []}}),
        )

    def published_ids(self):
        return [p["id"] for p in json.loads(self.paths.payloads.read_text())["payloads"]]


class IdentityTests(unittest.TestCase):
    def test_source_key_normalizes(self):
        self.assertEqual(util.source_key("https://GitHub.com/Owner/Repo/releases"), "github.com/owner/repo")
        self.assertEqual(util.source_key("https://github.com/o/r.git"), "github.com/o/r")
        self.assertEqual(util.source_key("https://codeberg.org/a/b"), "codeberg.org/a/b")
        self.assertIsNone(util.source_key("https://raw.githubusercontent.com/a/b/main/x.json"))
        self.assertIsNone(util.source_key("not a url"))

    def test_slug_matches_payload_manager_charset(self):
        self.assertEqual(util.slug("Disk Space Analyzer"), "disk-space-analyzer")
        self.assertEqual(util.slug("..ps5_tool!!"), "ps5_tool")
        self.assertRegex(util.slug("Ñandú v2.0"), r"^[a-z0-9._-]+$")

    def test_hint_regex_follows_version(self):
        rx = sync.hint_regex("ps5upload-13.1.20.elf", "v13.1.20")
        self.assertTrue(rx.match("ps5upload-13.1.23.elf"))
        self.assertFalse(rx.match("ps5upload-13.1.23.zip"))


class PickAssetTests(unittest.TestCase):
    slot = {"key": "github.com/someone/coolpayload", "name": "coolpayload", "hints": []}

    def names(self, *names):
        return [{"name": n, "browser_download_url": "u/" + n} for n in names]

    def test_prefers_ps5_elf_over_ps4_and_helpers(self):
        assets = self.names("coolpayload-ps4.elf", "coolpayload-ps5.elf", "coolpayload-helper.elf", "src.tar.gz")
        self.assertEqual(sync.pick_asset(assets, self.slot)["name"], "coolpayload-ps5.elf")

    def test_asset_pattern_wins_and_can_fail(self):
        slot = dict(self.slot, asset_pattern=r"^special\.elf$")
        self.assertEqual(sync.pick_asset(self.names("a.elf", "special.elf"), slot)["name"], "special.elf")
        self.assertIsNone(sync.pick_asset(self.names("a.elf"), slot))

    def test_previous_asset_name_is_followed_across_versions(self):
        assets = self.names("other-ps5.elf", "cool-1.3.elf")
        picked = sync.pick_asset(assets, self.slot, previous_asset="cool-1.2.elf", previous_version="v1.2")
        self.assertEqual(picked["name"], "cool-1.3.elf")

    def test_no_payload_files(self):
        self.assertIsNone(sync.pick_asset(self.names("README.md", "source.tar.gz"), self.slot))


class DiscoverWorkspace(Workspace):
    def http(self, orig=None, atlas=None):
        orig = (
            orig
            if orig is not None
            else {
                "payloads": [
                    {
                        "id": "cool",
                        "name": "Cool",
                        "source": "https://github.com/A/Cool/releases",
                        "source_direct": "https://github.com/A/Cool/releases/download/v1/cool-v1.elf",
                        "version": "v1",
                        "description": "desde el original",
                        "category": "Loaders",
                        "icon_key": "abc",
                    },
                ]
            }
        )
        atlas = (
            atlas
            if atlas is not None
            else {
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
        )
        return FakeHttp(
            json_routes={"https://raw/orig.json": orig, "https://raw/atlas.json": atlas},
            text_routes={
                "https://raw/atlas.toml": '["https://github.com/b/extra"]\nasset_pattern = "^extra"\n'
                "track_prerelease = true\n"
            },
        )


class DiscoverTests(DiscoverWorkspace):
    def test_merge_priority_dedupe_and_exclusions(self):
        result = discover.discover(self.paths, self.http())
        self.assertEqual(result["total"], 3)
        cat = self.catalog()
        cool = cat["github.com/a/cool"]
        self.assertEqual(cool["name"], "Cool")  # el original gana a atlas
        self.assertEqual(cool["description"], "desde el original")
        self.assertEqual(cool["seen_in"], ["original", "atlas"])
        self.assertEqual(cool["icon_key"], "abc")
        extra = cat["github.com/b/extra"]
        self.assertEqual(extra["asset_pattern"], "^extra")
        self.assertTrue(extra["include_prereleases"])
        self.assertEqual(extra["category"], DEFAULT_CATEGORY)
        self.assertEqual(cat["github.com/bad/pirate"]["status"], "excluded")

    def test_ids_never_change_once_assigned(self):
        discover.discover(self.paths, self.http())
        first = {k: v["id"] for k, v in self.catalog().items()}
        renamed = {"payloads": [{"id": "cool-renamed", "name": "Cool 2", "source": "https://github.com/a/cool"}]}
        discover.discover(self.paths, self.http(orig=renamed))
        self.assertEqual(self.catalog()["github.com/a/cool"]["id"], first["github.com/a/cool"])

    def test_new_sources_open_one_issue_but_not_on_first_run(self):
        http = self.http()
        discover.discover(self.paths, http, open_issue=True, issues=http.issues)
        self.assertEqual(http.issues.opened, [])
        atlas = {
            "payloads": [
                {"name": "Brand new", "source": "https://github.com/c/new"},
                {"name": "Another", "source": "https://github.com/d/another"},
            ]
        }
        http2 = self.http(atlas=atlas)
        result = discover.discover(self.paths, http2, open_issue=True, issues=http2.issues)
        self.assertEqual(sorted(result["new"]), ["github.com/c/new", "github.com/d/another"])
        issues = http2.issues.opened
        self.assertEqual(len(issues), 1)
        self.assertIn("(2)", issues[0]["title"])
        # lo que ya conocíamos de atlas sigue aunque atlas lo quite
        self.assertIn("github.com/b/extra", self.catalog())

    def test_failed_or_shrunk_upstream_keeps_previous_snapshot(self):
        big = {"payloads": [{"name": f"p{i}", "source": f"https://github.com/o/p{i}"} for i in range(20)]}
        discover.discover(self.paths, self.http(atlas=big))
        small = {"payloads": big["payloads"][:5]}
        discover.discover(self.paths, self.http(atlas=small))
        self.assertEqual(sum(1 for k in self.catalog() if k.startswith("github.com/o/")), 20)
        report = json.loads(self.paths.catalog.read_text())["upstreams"]
        self.assertEqual(report[1]["status"], "shrunk")
        discover.discover(self.paths, self.http(atlas=HttpError(500, "x")))
        self.assertEqual(sum(1 for k in self.catalog() if k.startswith("github.com/o/")), 20)

    def test_unchanged_discover_keeps_generated_timestamp(self):
        discover.discover(self.paths, self.http())
        first = self.paths.catalog.read_text()
        with patch.object(util, "now_utc", return_value=util.now_utc() + timedelta(hours=1)):
            discover.discover(self.paths, self.http())
        self.assertEqual(self.paths.catalog.read_text(), first)

    def test_id_collisions_get_owner_suffix(self):
        atlas = {
            "payloads": [
                {"name": "ftpsrv", "source": "https://github.com/one/ftpsrv"},
                {"name": "ftpsrv", "source": "https://github.com/two/ftpsrv"},
            ]
        }
        discover.discover(self.paths, self.http(orig={"payloads": []}, atlas=atlas))
        ids = sorted(s["id"] for s in self.catalog().values())
        self.assertIn("ftpsrv", ids)
        self.assertIn("ftpsrv-two", ids)

    def test_a_numbered_id_stays_within_the_schema_length(self):
        name = "x" * 200
        atlas = {"payloads": [{"name": name, "source": f"https://github.com/a/r{i}"} for i in (1, 2)]}
        discover.discover(self.paths, self.http(orig={"payloads": []}, atlas=atlas))
        ids = {s["id"] for k, s in self.catalog().items() if k.startswith("github.com/a/")}
        self.assertEqual(len(ids), 2)
        self.assertLessEqual(max(map(len, ids)), 127)  # maxLength de payloads.schema.json

    def test_same_name_from_different_repos_gets_author(self):
        atlas = {
            "payloads": [
                {
                    "id": "ps5-tailscale",
                    "name": "ps5-tailscale",
                    "source": "https://github.com/holdmysocks/ps5-tailscale",
                },
                {
                    "id": "ps5-tailscale-2",
                    "name": "ps5-tailscale",
                    "source": "https://github.com/neokuze/ps5-tailscale",
                    "author": "neokuze",
                },
                {"id": "solo", "name": "Solo", "source": "https://github.com/s/solo"},
                {"name": "ps5-tailscale", "source": "https://github.com/bad/pirate"},  # excluida: no cuenta
            ]
        }
        for _ in range(2):  # una segunda pasada no vuelve a añadir el autor
            discover.discover(self.paths, self.http(orig={"payloads": []}, atlas=atlas))
            cat = self.catalog()
            self.assertEqual(cat["github.com/holdmysocks/ps5-tailscale"]["name"], "ps5-tailscale (holdmysocks)")
            self.assertEqual(cat["github.com/neokuze/ps5-tailscale"]["name"], "ps5-tailscale (neokuze)")
            self.assertEqual(cat["github.com/s/solo"]["name"], "Solo")
            self.assertEqual(cat["github.com/bad/pirate"]["name"], "ps5-tailscale")
        # el id no cambia: sale del nombre de origen
        self.assertEqual(cat["github.com/holdmysocks/ps5-tailscale"]["id"], "ps5-tailscale")
        self.assertEqual(cat["github.com/neokuze/ps5-tailscale"]["id"], "ps5-tailscale-2")

    def test_renamed_repo_carried_over_keeps_its_suffix_once(self):
        both = {
            "payloads": [
                {"name": "Tool", "source": "https://github.com/a/tool"},
                {"name": "Tool", "source": "https://github.com/b/tool"},
            ]
        }
        discover.discover(self.paths, self.http(orig={"payloads": []}, atlas=both))
        # b/tool desaparece de los orígenes pero se conserva con su nombre ya distinguido
        discover.discover(self.paths, self.http(orig={"payloads": []}, atlas={"payloads": both["payloads"][:1]}))
        self.assertEqual(self.catalog()["github.com/b/tool"]["name"], "Tool (b)")
        # a/tool ya no choca con nadie: vuelve a su nombre de origen
        self.assertEqual(self.catalog()["github.com/a/tool"]["name"], "Tool")


class RemovedUpstreamTests(DiscoverWorkspace):
    """Quitar un origen de upstreams.toml quita lo que solo venía de él."""

    def setUp(self):
        super().setUp()
        self.base_upstreams = (self.tmp / "sources" / "upstreams.toml").read_text()
        with open(self.tmp / "sources" / "upstreams.toml", "a") as stream:
            stream.write(
                '\n[[upstream]]\nname = "tercero"\nlabel = "tercero"\ncatalog = "https://raw/tercero.json"\npriority = 4\n'
            )
        self.third = {
            "payloads": [
                {"name": "Solo tercero", "source": "https://github.com/j/only"},
                {"name": "Extra del tercero", "source": "https://github.com/b/extra"},  # también en atlas
            ]
        }

    def run_discover(self, **kw):
        http = self.http(**kw)
        http.json_routes["https://raw/tercero.json"] = self.third
        return discover.discover(self.paths, http)

    def remove_third(self):
        (self.tmp / "sources" / "upstreams.toml").write_text(self.base_upstreams)

    def test_removing_an_upstream_drops_what_only_it_listed(self):
        self.run_discover()
        self.assertEqual(self.catalog()["github.com/j/only"]["seen_in"], ["tercero"])
        self.remove_third()
        self.run_discover()
        cat = self.catalog()
        self.assertNotIn("github.com/j/only", cat)
        self.assertEqual(cat["github.com/b/extra"]["seen_in"], ["atlas"])  # lo tiene otro origen
        self.assertIn("github.com/a/cool", cat)

    def test_sources_that_vanished_from_a_kept_upstream_are_still_kept(self):
        self.third["payloads"].pop()  # el tercero no lista b/extra
        self.run_discover()
        self.run_discover(atlas={"payloads": []})  # atlas deja de listarlo
        self.assertEqual(self.catalog()["github.com/b/extra"]["seen_in"], [])  # se conserva como siempre
        self.remove_third()
        self.run_discover(atlas={"payloads": []})
        self.assertIn("github.com/b/extra", self.catalog())  # quitar el tercero no lo toca

    def test_override_does_not_keep_a_removed_upstream_payload_alive(self):
        with open(self.paths.overrides, "a") as stream:
            stream.write('\n["github.com/j/only"]\nid = "only-fixed"\nname = "Solo fijo"\n')
        self.run_discover()
        self.assertEqual(self.catalog()["github.com/j/only"]["name"], "Solo fijo")
        self.remove_third()
        self.run_discover()
        self.assertNotIn("github.com/j/only", self.catalog())
        self.run_discover()  # tampoco vuelve en la ejecución siguiente
        self.assertNotIn("github.com/j/only", self.catalog())


class SyncTests(Workspace):
    def setup_catalog(self):
        orig = {
            "payloads": [
                {
                    "id": "cool",
                    "name": "Cool",
                    "source": "https://github.com/a/cool/releases",
                    "description": "Cool payload",
                    "category": "Loaders",
                },
                {
                    "id": "zipped",
                    "name": "Zipped",
                    "source": "https://codeberg.org/z/zipped",
                    "extract_file": "inner.elf",
                },
                {"id": "broken", "name": "Broken", "source": "https://github.com/x/broken"},
            ]
        }
        self.discover_with(orig)

    def make_http(self, cool_version="v1.0", cool_bytes=b"\x7fELF-cool-1"):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("inner.elf", b"\x7fELF-zipped")
            zf.writestr("readme.txt", b"hola")
        zip_bytes = buf.getvalue()
        cool = gh_release(cool_version, [(f"cool-{cool_version}.elf", cool_bytes), ("cool-ps4.elf", b"x")])
        zipped = gh_release("2.0", [("zipped.zip", zip_bytes)])
        for asset in zipped["assets"]:
            del asset["digest"]  # Gitea no publica digest
        files = {
            a["browser_download_url"]: d
            for rel, pairs in (
                (cool, [(f"cool-{cool_version}.elf", cool_bytes), ("cool-ps4.elf", b"x")]),
                (zipped, [("zipped.zip", zip_bytes)]),
            )
            for a, (_, d) in zip(rel["assets"], pairs)
        }
        return FakeHttp(
            json_routes={
                "https://api.github.com/repos/a/cool/releases?per_page=30": [cool],
                "https://codeberg.org/api/v1/repos/z/zipped/releases?limit=30": [zipped],
            },
            files=files,
        )

    def test_a_new_extract_file_correction_applies_to_an_unchanged_zip(self):
        orig = {"payloads": [{"id": "z", "name": "Z", "source": "https://github.com/z/z"}]}
        self.discover_with(orig)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("z.elf", b"\x7fELF-old-loader")
            zf.writestr("out/z.bin", b"BIN-the-real-payload")
        rel = gh_release("v1", [("z.zip", buf.getvalue())])
        http = FakeHttp(
            json_routes={"https://api.github.com/repos/z/z/releases?per_page=30": [rel]},
            files={rel["assets"][0]["browser_download_url"]: buf.getvalue()},
        )
        run_sync(self.paths, http, publish=True)
        with open(self.paths.overrides, "a") as stream:
            stream.write('\n["github.com/z/z"]\nextract_file = "z.bin"\n')
        self.discover_with(orig)
        self.assertEqual(run_sync(self.paths, http, publish=True)["counts"]["updated"], 1)
        payload = json.loads(self.paths.payloads.read_text())["payloads"][0]
        self.assertEqual(payload["checksum"], sha(b"BIN-the-real-payload"))
        # Ya aplicada (por nombre sin carpeta, como la extracción), la siguiente pasada no descarga.
        self.assertEqual(run_sync(self.paths, http, publish=True)["counts"]["unchanged"], 1)

    def test_dry_run_plans_without_writing(self):
        self.setup_catalog()
        http = self.make_http()
        report = run_sync(self.paths, http, publish=False)
        self.assertEqual(report["counts"]["planned"], 2)
        self.assertEqual(report["counts"]["failed"], 1)
        self.assertFalse(self.paths.payloads.exists())
        self.assertEqual(http.release.uploads, [])

    def test_publish_then_unchanged_then_update_then_prune(self):
        self.setup_catalog()
        http = self.make_http()
        report = run_sync(self.paths, http, publish=True)
        self.assertEqual(report["counts"], {"unchanged": 0, "updated": 2, "planned": 0, "failed": 1, "excluded": 1})
        self.assertEqual(len(http.release.uploads), 2)
        doc = json.loads(self.paths.payloads.read_text())
        by_id = {p["id"]: p for p in doc["payloads"]}
        self.assertEqual(by_id["cool"]["filename"], "cool_v1.0.elf")
        self.assertEqual(by_id["cool"]["checksum"], sha(b"\x7fELF-cool-1"))
        self.assertTrue(by_id["cool"]["url"].endswith("/releases/download/payloads-mirror/cool_v1.0.elf"))
        self.assertEqual(by_id["zipped"]["checksum"], sha(b"\x7fELF-zipped"))
        self.assertNotIn("broken", by_id)
        self.assertIn("cool_v1.0.elf", self.paths.sums.read_text())
        outputs.render(self.paths)
        readme_en = self.paths.readmes["en"].read_text()
        self.assertIn("| **Cool** | `v1.0` | Cool payload |", readme_en)
        self.assertIn("| Payload | Version | Description | Updated | Source | Download |", readme_en)
        self.assertIn("[Download](https://github.com/", readme_en)
        self.assertIn("**2 payloads published**", readme_en)
        self.assertIn("(README.es.md)", readme_en)  # enlace a la versión en español
        self.assertNotIn("Descargar", readme_en)
        readme_es = self.paths.readmes["es"].read_text()
        self.assertIn("| **Cool** | `v1.0` | Cool payload |", readme_es)
        self.assertIn("| Payload | Versión | Descripción | Actualizado | Fuente | Descarga |", readme_es)
        self.assertIn("[Descargar](https://github.com/", readme_es)
        self.assertIn("**2 payloads publicados**", readme_es)
        self.assertIn("(README.md)", readme_es)  # enlace de vuelta al inglés
        for readme in (readme_en, readme_es):
            self.assertNotIn("Visto en", readme)
            self.assertNotIn("| Seen in", readme)

        # segunda pasada sin cambios: nada se descarga ni se sube
        http2 = self.make_http()
        http2.release = http.release
        uploads = len(http.release.uploads)
        report = run_sync(self.paths, http2, publish=True)
        self.assertEqual(report["counts"]["unchanged"], 2)
        self.assertEqual(len(http.release.uploads), uploads)

        # nueva versión: se sube la nueva y prune borra la vieja
        http3 = self.make_http(cool_version="v1.1", cool_bytes=b"\x7fELF-cool-2")
        http3.release = http.release
        run_sync(self.paths, http3, publish=True)
        self.assertIn("cool_v1.1.elf", http3.release.assets)
        # dentro del margen no se borra nada, solo se anota
        self.assertEqual(run_prune(self.paths, http3, apply=True), [])
        self.assertIn("cool_v1.0.elf", http3.release.assets)
        self.assertIn("cool_v1.0.elf", json.loads(self.paths.retired.read_text()))
        listed = run_prune(self.paths, http3, apply=False, grace_hours=0)
        self.assertEqual(listed, ["cool_v1.0.elf"])
        self.assertIn("cool_v1.0.elf", http3.release.assets)
        run_prune(self.paths, http3, apply=True, grace_hours=0)
        self.assertNotIn("cool_v1.0.elf", http3.release.assets)
        self.assertEqual(json.loads(self.paths.retired.read_text()), {})

    def test_reupload_with_same_version_gets_new_name(self):
        self.setup_catalog()
        http = self.make_http()
        run_sync(self.paths, http, publish=True, only="cool")
        http2 = self.make_http(cool_bytes=b"\x7fELF-cool-1-fixed")
        http2.release = http.release
        # el autor re-sube el fichero: cambia el id del asset
        cool = http2.json_routes["https://api.github.com/repos/a/cool/releases?per_page=30"][0]
        cool["assets"][0]["id"] = 99
        run_sync(self.paths, http2, publish=True, only="cool")
        state = util.read_json(self.paths.state, {})
        self.assertRegex(state["cool"]["filename"], r"^cool_v1\.0_[0-9a-f]{8}\.elf$")

    def test_digest_mismatch_is_rejected(self):
        self.setup_catalog()
        http = self.make_http()
        url = http.json_routes["https://api.github.com/repos/a/cool/releases?per_page=30"][0]["assets"][0][
            "browser_download_url"
        ]
        http.files[url] = b"tampered"
        report = run_sync(self.paths, http, publish=True, only="cool")
        self.assertEqual(report["counts"]["failed"], 1)
        self.assertNotIn("cool_v1.0.elf", http.release.assets)

    def test_build_number_tag_is_published_as_date(self):
        self.setup_catalog()
        http = self.make_http(cool_version="48007192576")
        run_sync(self.paths, http, publish=True, only="cool")
        state = util.read_json(self.paths.state, {})
        self.assertEqual(state["cool"]["version"], "2026.12.01")
        self.assertEqual(state["cool"]["filename"], "cool_2026.12.01.elf")
        # una segunda pasada no lo vuelve a subir
        http2 = self.make_http(cool_version="48007192576")
        http2.release = http.release
        report = run_sync(self.paths, http2, publish=True, only="cool")
        self.assertEqual(report["counts"]["unchanged"], 1)
        self.assertEqual(http.release.uploads, ["cool_2026.12.01.elf"])


class PruneTests(Workspace):
    def test_an_empty_catalog_deletes_nothing(self):
        util.write_json(self.paths.payloads, {"payloads": []})
        release = MemoryRelease()
        release.exists = True
        release.assets["cool_v1.0.elf"] = {"name": "cool_v1.0.elf", "size": 1, "sha256": "x"}
        self.assertEqual(outputs.prune(self.paths, release, apply=True, grace_hours=0), [])
        self.assertEqual(list(release.assets), ["cool_v1.0.elf"])


class FailureTrackingTests(Workspace):
    CATALOG = {
        "sources": [
            {
                "id": "broken",
                "key": "github.com/owner/broken",
                "name": "Broken",
                "source": "https://github.com/owner/broken/releases",
                "status": "active",
            }
        ]
    }
    FAILURE = [{"id": "broken", "status": "failed", "reason": "HTTP 404"}]

    def test_repeated_failures_open_one_issue_per_streak_and_never_exclude(self):
        issues = MemoryIssues()
        with patch.object(sync, "FAILURE_WARN_THRESHOLD", 2):
            sync._update_failure_state(self.paths, self.CATALOG, self.FAILURE, issues)
            self.assertEqual(issues.opened, [])
            for _ in range(30):
                sync._update_failure_state(self.paths, self.CATALOG, self.FAILURE, issues)
            self.assertEqual(len(issues.opened), 1)
            entry = util.read_json(self.paths.failure_state, {})["broken"]
            self.assertEqual(entry["failures"], 31)
            self.assertTrue(entry["warned"])
            # Vuelve a funcionar: contador a cero; una racha nueva abre otra issue.
            ok = [{"id": "broken", "status": "unchanged", "reason": ""}]
            sync._update_failure_state(self.paths, self.CATALOG, ok, issues)
            self.assertEqual(util.read_json(self.paths.failure_state, {}), {})
            sync._update_failure_state(self.paths, self.CATALOG, self.FAILURE, issues)
            sync._update_failure_state(self.paths, self.CATALOG, self.FAILURE, issues)
        self.assertEqual(len(issues.opened), 2)
        issue = issues.opened[0]
        self.assertIn("Payload con fallos repetidos: broken", issue["title"])
        self.assertIn("no lo excluye ni lo borra", issue["body"])

    def test_failing_source_keeps_its_published_copy(self):
        orig = {"payloads": [{"name": "Cool", "source": "https://github.com/a/cool"}]}
        self.discover_with(orig)
        data = b"\x7fELF-cool"
        url = "https://api.github.com/repos/a/cool/releases?per_page=30"
        release = gh_release("v1.0", [("cool.elf", data)])
        http = FakeHttp(json_routes={url: [release]}, files={"https://dl.example/v1.0/cool.elf": data})
        run_sync(self.paths, http, publish=True)
        self.assertEqual(self.published_ids(), ["cool"])
        http.json_routes[url] = HttpError(404, url, "Not Found")  # el autor borra el repo
        for _ in range(30):
            report = run_sync(self.paths, http, publish=True)
            self.assertEqual(report["counts"]["failed"], 1)
        self.assertEqual(self.published_ids(), ["cool"])
        self.assertEqual(util.read_json(self.paths.failure_state, {})["cool"]["failures"], 30)
        run_prune(self.paths, http, apply=True)
        self.assertIn("cool_v1.0.elf", http.release.assets)

    def test_failed_github_issue_alerts_are_retried(self):
        issues = MemoryIssues(fail_next=True)
        with patch.object(sync, "FAILURE_WARN_THRESHOLD", 1):
            sync._update_failure_state(self.paths, self.CATALOG, self.FAILURE, issues)
            self.assertFalse(util.read_json(self.paths.failure_state, {})["broken"]["warned"])
            # Aunque esta ejecución no traiga resultado para él, se reintenta la issue.
            sync._update_failure_state(self.paths, self.CATALOG, [], issues)
        self.assertEqual(len(issues.opened), 1)
        self.assertTrue(util.read_json(self.paths.failure_state, {})["broken"]["warned"])

    def test_success_resets_the_consecutive_failure_count(self):
        sync._update_failure_state(self.paths, self.CATALOG, self.FAILURE, MemoryIssues())
        sync._update_failure_state(
            self.paths, self.CATALOG, [{"id": "broken", "status": "updated", "reason": ""}], MemoryIssues()
        )
        self.assertEqual(util.read_json(self.paths.failure_state, {}), {})

    def test_transient_errors_do_not_count(self):
        self.discover_with({"payloads": [{"name": "Cool", "source": "https://github.com/a/cool"}]})
        url = "https://api.github.com/repos/a/cool/releases?per_page=30"
        for status in (0, 429, 503):  # sin respuesta, rate limit, 5xx
            run_sync(self.paths, FakeHttp(json_routes={url: HttpError(status, url)}), publish=True)
            self.assertEqual(util.read_json(self.paths.failure_state, {}), {}, status)
        run_sync(self.paths, FakeHttp(json_routes={url: HttpError(404, url)}), publish=True)
        self.assertEqual(util.read_json(self.paths.failure_state, {})["cool"]["failures"], 1)

    def test_sources_no_longer_active_are_forgotten(self):
        sync._update_failure_state(self.paths, self.CATALOG, self.FAILURE, MemoryIssues())
        excluded = {"sources": [{**self.CATALOG["sources"][0], "status": "excluded"}]}
        sync._update_failure_state(self.paths, excluded, [], MemoryIssues())
        self.assertEqual(util.read_json(self.paths.failure_state, {}), {})


class ParallelSyncTests(Workspace):
    def test_sync_processes_independent_sources_concurrently(self):
        orig = {"payloads": [{"name": f"P{i}", "source": f"https://github.com/o/p{i}"} for i in range(4)]}
        self.discover_with(orig)
        barrier = threading.Barrier(4, timeout=5)  # solo se abre si las cuatro consultas van a la vez

        class ConcurrentHttp(FakeHttp):
            def get_json(self, url, use_cache=True):
                barrier.wait()
                return super().get_json(url, use_cache)

        routes = {
            f"https://api.github.com/repos/o/p{i}/releases?per_page=30": [gh_release("v1", [(f"p{i}.elf", b"x")])]
            for i in range(4)
        }
        report = run_sync(self.paths, ConcurrentHttp(json_routes=routes), publish=False)
        self.assertEqual(report["counts"]["planned"], 4)


class ReleaseChoiceTests(unittest.TestCase):
    def test_skips_drafts_and_prereleases_unless_tracked(self):
        url = "https://api.github.com/repos/o/r/releases?per_page=30"
        releases = [{"tag_name": "v3", "draft": True}, {"tag_name": "v2-beta", "prerelease": True}, {"tag_name": "v1"}]
        http = FakeHttp(json_routes={url: releases})
        self.assertEqual(sync.latest_release(http, "github.com/o/r", False)["tag_name"], "v1")
        self.assertEqual(sync.latest_release(http, "github.com/o/r", True)["tag_name"], "v2-beta")
        only_pre = FakeHttp(json_routes={url: releases[:2]})
        with self.assertRaisesRegex(LookupError, "pre-releases"):
            sync.latest_release(only_pre, "github.com/o/r", False)

    def test_paginates_until_it_finds_a_stable_release(self):
        base = "https://api.github.com/repos/o/r/releases?per_page=30"
        routes = {
            f"{base}&page={page}": [
                {"tag_name": f"nightly-{page}-{index}", "prerelease": True, "draft": False} for index in range(30)
            ]
            for page in range(1, 6)
        }
        routes[f"{base}&page=6"] = [{"tag_name": "v1.0.0", "prerelease": False, "draft": False}]
        http = FakeHttp(json_routes=routes)
        self.assertEqual(sync.latest_release(http, "github.com/o/r", False)["tag_name"], "v1.0.0")
        self.assertEqual(http.calls, 6)

    def test_a_host_that_ignores_the_page_parameter_does_not_loop_forever(self):
        class EndlessHttp(FakeHttp):
            def get_json(self, url, use_cache=True):
                self.calls += 1
                if self.calls > 40:
                    raise AssertionError("bucle infinito de paginación")
                return [{"tag_name": f"nightly-{i}", "prerelease": True, "draft": False} for i in range(30)]

        http = EndlessHttp()
        with self.assertRaisesRegex(LookupError, "pre-releases"):
            sync.latest_release(http, "github.com/o/r", False)
        self.assertEqual(http.calls, 10)


class VersionTests(unittest.TestCase):
    rel = {"tag_name": "48007192576", "name": "Nightly build", "published_at": "2026-12-08T07:05:20Z"}

    def test_tag_unless_it_is_a_build_number(self):
        self.assertEqual(sync.release_version(dict(self.rel, tag_name="v1.2")), "v1.2")
        self.assertEqual(sync.release_version(dict(self.rel, tag_name="20261208")), "20261208")
        self.assertEqual(sync.release_version(self.rel), "2026.12.08")
        self.assertEqual(sync.release_version(dict(self.rel, tag_name="")), "Nightly build")


class MalformedUpstreamTests(Workspace):
    """Un dato raro en un catálogo de origen no debe tumbar discover ni colarse al catálogo."""

    def http(self, orig=None, atlas=None):
        orig = (
            orig
            if orig is not None
            else {"payloads": [{"id": "cool", "name": "Cool", "source": "https://github.com/a/cool"}]}
        )
        atlas = (
            atlas
            if atlas is not None
            else {"payloads": [{"id": "extra", "name": "Extra", "source": "https://github.com/b/extra"}]}
        )
        return FakeHttp(
            json_routes={
                "https://raw/orig.json": orig,
                "https://raw/atlas.json": atlas,
                "https://raw/orig-icons.json": {"icons": {}},
            },
            text_routes={"https://raw/atlas.toml": ""},
        )

    def test_non_string_fields_are_dropped_instead_of_crashing(self):
        orig = {
            "payloads": [
                {
                    "name": 123,
                    "description": {"not": "text"},
                    "icon_key": 5,
                    "category": ["Loaders"],
                    "author": None,
                    "include_prereleases": "yes",
                    "source": "https://github.com/a/weird",
                },
                {"name": "ok", "source": "https://github.com/a/ok", "description": "texto"},
            ]
        }
        discover.discover(self.paths, self.http(orig=orig))
        cat = self.catalog()
        weird = cat["github.com/a/weird"]
        self.assertEqual(weird["name"], "weird")  # cae al nombre del repo
        self.assertNotIn("description", weird)
        self.assertNotIn("icon_key", weird)
        self.assertNotIn("include_prereleases", weird)
        self.assertEqual(cat["github.com/a/ok"]["description"], "texto")

    def test_override_values_with_the_wrong_type_are_ignored(self):
        with open(self.paths.overrides, "a") as stream:
            stream.write('["github.com/a/cool"]\nname = 7\nasset_pattern = 3\ninclude_prereleases = "yes"\n')
        discover.discover(self.paths, self.http())
        cool = self.catalog()["github.com/a/cool"]
        self.assertEqual(cool["name"], "Cool")
        self.assertNotIn("asset_pattern", cool)
        self.assertNotIn("include_prereleases", cool)

    def test_a_wrong_or_unknown_override_field_is_warned_about(self):
        with open(self.paths.overrides, "a") as stream:
            stream.write(
                '["github.com/a/cool"]\ninclude_prereleases = "true"\nnmae = "Typo"\n'
                'description = "Bien"\nicon = false\n'
            )
        logged = []
        with patch.object(util, "log", lambda *parts: logged.append(" ".join(map(str, parts)))):
            slots.load_overrides(self.paths)
        warnings = [line for line in logged if "overrides.toml" in line]
        self.assertEqual(len(warnings), 2, warnings)
        self.assertTrue(any("include_prereleases" in line for line in warnings))
        self.assertTrue(any("nmae" in line for line in warnings))

    def test_a_skip_or_reason_with_the_wrong_type_is_not_applied(self):
        with open(self.paths.overrides, "a") as stream:
            stream.write('["github.com/a/cool"]\nskip = "false"\n\n["github.com/b/extra"]\nskip = true\nreason = 5\n')
        discover.discover(self.paths, self.http())
        catalog = self.catalog()
        self.assertEqual(catalog["github.com/a/cool"]["status"], "active")
        self.assertEqual(catalog["github.com/b/extra"]["status"], "excluded")
        self.assertEqual(catalog["github.com/b/extra"]["reason"], "excluido a mano")

    def test_a_broken_override_pattern_is_flagged_when_loading(self):
        with open(self.paths.overrides, "a") as stream:
            stream.write('["github.com/a/cool"]\nasset_pattern = "^[unclosed"\n')
        with self.assertRaisesRegex(ValueError, "asset_pattern"):
            slots.load_overrides(self.paths)

    def test_a_broken_upstream_hint_pattern_is_ignored(self):
        http = self.http()
        http.text_routes["https://raw/atlas.toml"] = (
            '["https://github.com/b/extra"]\nasset_pattern = "^[bad"\ntrack_prerelease = true\n'
        )
        discover.discover(self.paths, http)
        extra = self.catalog()["github.com/b/extra"]
        self.assertNotIn("asset_pattern", extra)
        self.assertTrue(extra["include_prereleases"])

    def test_a_damaged_date_in_health_and_retired_is_tolerated(self):
        util.write_json(
            self.paths.sync_report,
            {"publish": True, "finished": "2026-12-15T12:00:00+00:00", "counts": {}, "results": []},
        )
        util.write_json(self.paths.catalog, {"counts": {"total": 1, "excluded": 0}})
        util.write_json(self.paths.payloads, {"payloads": [{"filename": "kept.elf"}]})
        util.write_json(self.paths.health, {"last_check": "not-a-date", "payloads_published": 0})
        self.assertTrue(outputs.health(self.paths))

        http = FakeHttp()
        http.release.exists = True
        http.release.assets = {"old.elf": {"name": "old.elf", "size": 1, "sha256": "x"}}
        util.write_json(self.paths.retired, {"old.elf": "not-a-date"})
        self.assertEqual(run_prune(self.paths, http, apply=True), [])
        self.assertIn("old.elf", http.release.assets)

    def test_a_broken_asset_pattern_fails_only_that_payload(self):
        util.write_json(
            self.paths.catalog,
            {
                "sources": [
                    {
                        "id": "cool",
                        "key": "github.com/a/cool",
                        "name": "Cool",
                        "source": "https://github.com/a/cool/releases",
                        "status": "active",
                        "asset_pattern": "^[broken",
                    },
                    {
                        "id": "ok",
                        "key": "github.com/a/ok",
                        "name": "Ok",
                        "source": "https://github.com/a/ok/releases",
                        "status": "active",
                    },
                ]
            },
        )
        http = self.http()
        http.json_routes["https://api.github.com/repos/a/cool/releases?per_page=30"] = [
            gh_release("v1", [("cool.elf", b"x")])
        ]
        http.json_routes["https://api.github.com/repos/a/ok/releases?per_page=30"] = [
            gh_release("v1", [("ok.elf", b"y")])
        ]
        report = run_sync(self.paths, http, publish=False)
        self.assertEqual(report["counts"]["failed"], 1)
        self.assertEqual(report["counts"]["planned"], 1)
        failed = next(r for r in report["results"] if r["status"] == "failed")
        self.assertIn("asset_pattern", failed["reason"])


class RepoOverridesTests(unittest.TestCase):
    """Las correcciones reales de sources/manual/overrides.toml."""

    def test_known_duplicates_are_skipped(self):
        overrides = slots.load_overrides(Paths(REPO_ROOT))
        self.assertTrue(overrides["github.com/hsgod/ps5-fpsunlocker-gta6"]["skip"])
        self.assertNotIn("github.com/hsgod/vicetuner", overrides)


class DescriptionTests(unittest.TestCase):
    def test_missing_descriptions_get_a_neutral_fallback(self):
        self.assertEqual(
            outputs.payload_description({"key": "github.com/example/payload"}),
            "Community PS5 payload from example.",
        )
        self.assertEqual(
            outputs.payload_description({"key": "github.com/example/payload", "description": "  Reviewed.  "}),
            "Reviewed.",
        )


class HealthTests(Workspace):
    def test_health_reports_sources_failing_repeatedly(self):
        util.write_json(
            self.paths.sync_report,
            {"publish": True, "finished": "2026-12-15T12:00:00+00:00", "counts": {}, "results": []},
        )
        util.write_json(self.paths.catalog, {"counts": {"total": 2, "excluded": 1}})
        util.write_json(self.paths.payloads, {"payloads": [{"id": "active"}]})
        util.write_json(self.paths.failure_state, {"dead": {"failures": 5}, "flaky": {"failures": 1}})

        self.assertTrue(outputs.health(self.paths))
        self.assertEqual(util.read_json(self.paths.health, {})["sources_failing_repeatedly"], 1)

    def test_unchanged_health_is_rewritten_only_after_a_week(self):
        finished = "2026-12-15T12:00:00+00:00"
        util.write_json(self.paths.sync_report, {"publish": True, "finished": finished, "counts": {}, "results": []})
        util.write_json(self.paths.catalog, {"counts": {}})
        self.assertTrue(outputs.health(self.paths))
        for days, rewritten in ((6, False), (7, True)):
            later = datetime.fromisoformat(finished) + timedelta(days=days)
            with patch.object(util, "now_utc", return_value=later):
                self.assertEqual(outputs.health(self.paths), rewritten, days)


class RenderTests(unittest.TestCase):
    def test_cell_escapes_pipes_and_truncates(self):
        self.assertEqual(util.cell("a | b\nc"), "a \\| b c")
        self.assertTrue(util.cell("x" * 300).endswith("…"))

    def test_replace_block_appends_missing_markers(self):
        out = outputs.replace_block("# T\n", "<!-- A -->", "<!-- B -->", "body")
        self.assertIn("<!-- A -->\nbody\n<!-- B -->", out)

    def test_render_stats_include_icon_coverage(self):
        with tempfile.TemporaryDirectory() as td:
            paths = Paths(Path(td))
            paths.payloads.parent.mkdir(parents=True, exist_ok=True)
            paths.payloads.write_text(
                json.dumps(
                    {
                        "payloads": [
                            {
                                "name": "One",
                                "version": "v1",
                                "last_update": "2026-12-01",
                                "source": "https://github.com/example/one",
                                "url": "https://github.com/example/one/releases/download/v1/one.elf",
                                "icon_key": "key",
                                "category": "Tools",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            paths.catalog.parent.mkdir(parents=True, exist_ok=True)
            paths.catalog.write_text(json.dumps({"counts": {"active": 1, "excluded": 0}}), encoding="utf-8")
            for readme in paths.readmes.values():
                readme.write_text("# Test\n", encoding="utf-8")
            outputs.render(paths)
            self.assertIn("icon coverage: 1/1", paths.readmes["en"].read_text())
            self.assertIn("iconos: 1/1", paths.readmes["es"].read_text())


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


class FakeRepo:
    """Sustituye a GitRepo: ficheros en memoria y registro de qué repos se abren."""

    repos: dict[str, dict[str, bytes]] = {}
    opened: list[str] = []

    def __init__(self, key, workdir):
        FakeRepo.opened.append(key)
        self.content = FakeRepo.repos[key]
        self.files = {path: sha(data) for path, data in self.content.items()}

    def read(self, path):
        return self.content[path]


class IconChoiceTests(unittest.TestCase):
    def test_prefers_console_icon_then_logo_and_skips_foreign_art(self):
        files = [
            "docs/logo.png",
            "ps5/icon0.png",
            "Cool.png",
            "README.md",
            "assets/banner.png",
            "docs/screenshot-1.png",
            "src/ui/icons/icon_close.png",
            "node_modules/x/logo.png",
            "external/ps5-payload-sdk/samples/app/icon0.png",
            ".idea/icon.png",
        ]
        # icon0 es el icono de app de PS5; el resto son de otros proyectos o no son iconos
        self.assertEqual(
            icons.icon_candidates(files, "github.com/a/cool"), ["ps5/icon0.png", "docs/logo.png", "Cool.png"]
        )

    def test_page_urls_become_raw_image_urls(self):
        self.assertEqual(
            icons.raw_image_url("https://github.com/quer3q/kraken-mount/blob/main/docs/logo.png"),
            "https://raw.githubusercontent.com/quer3q/kraken-mount/main/docs/logo.png",
        )
        self.assertEqual(
            icons.raw_image_url("https://codeberg.org/a/b/src/branch/main/icon.png"),
            "https://codeberg.org/a/b/raw/branch/main/icon.png",
        )
        self.assertEqual(icons.raw_image_url("https://example.com/i.png"), "https://example.com/i.png")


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

    def test_automatic_search_rejects_banners_and_favicons(self):
        for size in ((600, 100), (32, 32)):
            with self.assertRaises(ValueError):
                icons.image_to_icon(png(*size), strict=True)
        self.assert_payload_manager_icon(icons.image_to_icon(png(600, 100)))  # a mano sí vale

    def test_svg_is_kept_as_svg_but_rejects_banners_and_active_content(self):
        svg = b'<?xml version="1.0"?>\n<!-- c -->\n<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">\n  <rect/>\n</svg>'
        data = icons.image_to_icon(svg, strict=True)
        self.assertTrue(data.startswith("data:image/svg+xml;base64,"))
        with self.assertRaises(ValueError):
            icons.image_to_icon(svg.replace(b"0 0 10 10", b"0 0 100 10"), strict=True)
        with self.assertRaisesRegex(ValueError, "scripts"):
            icons.image_to_icon(b'<svg viewBox="0 0 10 10"><script>alert(1)</script></svg>')
        with self.assertRaisesRegex(ValueError, "SVG no cuadrado"):
            icons.image_to_icon(b'<svg width="600" height="100"><rect/></svg>', strict=True)
        with self.assertRaisesRegex(ValueError, "sin proporciones"):
            icons.image_to_icon(b"<svg><rect/></svg>", strict=True)

    def test_svg_external_references_and_entities_are_rejected(self):
        for raw in (
            b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
            b"<style>@import url(https://evil.example/t.css);</style><rect/></svg>",
            b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
            b'<rect width="10" height="10" fill="url(https://evil.example/p.png)"/></svg>',
            b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
            b'<image href="data:image/svg+xml;base64,PHN2Zz48L3N2Zz4="/></svg>',
            b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect onclick="&#x61;lert(1)"/></svg>',
        ):
            with self.assertRaises(ValueError):
                icons.image_to_icon(raw, strict=True)

    def test_a_comment_cannot_hide_active_content(self):
        for raw in (
            b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><scr<!-- x -->ipt>alert(1)</script></svg>',
            b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10" on<!-- -->load="alert(1)"><rect/></svg>',
            b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><!-- <script>x</script> --><rect/></svg>',
        ):
            with self.assertRaises(ValueError):
                icons.image_to_icon(raw)

    def test_a_namespace_prefix_cannot_hide_active_content(self):
        for element in ("s:script", "s:foreignObject"):
            raw = (
                '<svg xmlns="http://www.w3.org/2000/svg" xmlns:s="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
                f"<{element}>alert(1)</{element}><rect/></svg>"
            )
            with self.assertRaises(ValueError, msg=element):
                icons.image_to_icon(raw.encode(), strict=True)

    def test_svg_internal_references_and_embedded_rasters_are_accepted(self):
        for text in (
            '<svg viewBox="0 0 10 10"><rect fill="url(#g)"/></svg>',
            '<svg viewBox="0 0 10 10"><rect fill="url(\'#g\')"/></svg>',
            '<svg viewBox="0 0 10 10"><rect style="fill:url( \'#g\' )"/></svg>',
            "<svg viewBox='0 0 10 10'><rect fill='url(\"#g\")'/></svg>",
            '<svg viewBox="0 0 10 10"><image href="data:image/png;base64,iVBORw0KGgo="/></svg>',
            '<svg viewBox="0 0 10 10"><image xlink:href="data:image/jpeg;base64,/9j/4A=="/></svg>',
        ):
            self.assertTrue(icons.svg_is_safe(text), text)
        for text in (
            "<svg><rect fill=\"url('https://evil.example/p.png')\"/></svg>",
            '<svg><rect fill="url( //evil.example/p.png)"/></svg>',
            '<svg><image href="data:text/html;base64,PGh0bWw+"/></svg>',
            '<svg><image href="data:image/svg+xml,%3Csvg%3E"/></svg>',
        ):
            self.assertFalse(icons.svg_is_safe(text), text)

    def test_valid_icon_checks_the_actual_bytes_not_only_the_prefix(self):
        def uri(prefix, raw):
            return prefix + base64.b64encode(raw).decode()

        self.assertTrue(icons.valid_icon(icons.image_to_icon(png(64, 64))))
        self.assertFalse(icons.valid_icon(uri("data:image/png;base64,", b"not a png")))
        self.assertFalse(icons.valid_icon("data:image/png;base64,@@@@"))
        self.assertFalse(icons.valid_icon(uri("data:image/svg+xml;base64,", b"<svg><script>alert(1)</script></svg>")))
        self.assertFalse(icons.valid_icon(uri("data:image/svg+xml;base64,", b"<html></html>")))
        self.assertTrue(icons.valid_icon(uri("data:image/svg+xml;base64,", b'<svg viewBox="0 0 1 1"/>')))

    def test_category_fallback_icons_are_safe_and_distinct(self):
        categories = [
            "Utilities & Tools",
            "System & Jailbreak",
            "Graphics & Performance",
            "Files & Saves",
            "Networking & Servers",
            "Games",
            "Loaders",
            "Game Patches",
            "Monitoring & Debugging",
        ]
        drawn = [icons.category_fallback_icon(category) for category in categories]
        for data in drawn:
            self.assert_payload_manager_icon(data)
            self.assertTrue(data.startswith("data:image/svg+xml;base64,"))
        self.assertEqual(len(set(drawn)), len(categories))
        self.assertEqual(icons.category_fallback_icon("Unknown"), drawn[0])


@needs_pillow
class IconPipelineTests(Workspace):
    def setUp(self):
        super().setUp()
        with open(self.paths.overrides, "a", encoding="utf-8") as out:
            out.write(
                '\n["github.com/m/manual"]\nicon = "https://github.com/m/manual/blob/main/docs/logo.png"\n'
                '\n["github.com/n/nopic"]\nicon = false\n'
            )
        self.upstream_icon = icons.image_to_icon(png(128, 128))
        self.upstream_key = sha(self.upstream_icon.encode())
        orig = {
            "payloads": [
                {"id": "cool", "name": "Cool", "source": "https://github.com/a/cool", "icon_key": self.upstream_key},
                {"id": "found", "name": "Found", "source": "https://github.com/f/found"},
                {"id": "manual", "name": "Manual", "source": "https://github.com/m/manual"},
                {"id": "nopic", "name": "Nopic", "source": "https://github.com/n/nopic"},
                {"id": "bare", "name": "Bare", "source": "https://codeberg.org/b/bare"},
            ]
        }
        self.discover_with(orig)
        self.found_png = png(512, 512, "RGBA")
        FakeRepo.opened = []
        FakeRepo.repos = {
            "github.com/a/cool": {"icon0.png": png(256, 256)},
            "github.com/f/found": {
                "README.md": b"#",
                "assets/banner.png": png(900, 200),
                "assets/icon0.png": self.found_png,
            },
            "github.com/m/manual": {"icon0.png": png(256, 256)},
            "github.com/n/nopic": {"icon0.png": png(256, 256)},
            "codeberg.org/b/bare": {"src/main.c": b"int main;"},
        }
        self.manual_png = png(300, 300, noise=True)

    def http(self, upstream_ok=True):
        routes = {
            "https://raw/orig-icons.json": {
                "icons": {self.upstream_key: self.upstream_icon, "unused": self.upstream_icon}
            }
        }
        if not upstream_ok:
            routes = {"https://raw/orig-icons.json": HttpError(503, "https://raw/orig-icons.json")}
        return FakeHttp(
            json_routes=routes, files={"https://raw.githubusercontent.com/m/manual/main/docs/logo.png": self.manual_png}
        )

    def publish(self):
        ids = [s["id"] for s in json.loads(self.paths.catalog.read_text())["sources"] if s["status"] == "active"]
        util.write_json(
            self.paths.state,
            {
                i: {
                    "filename": f"{i}.elf",
                    "source_direct": "https://x/" + i,
                    "version": "v1",
                    "last_update": "2026-12-01",
                    "checksum": sha(i.encode()),
                }
                for i in ids
            },
        )
        doc = outputs.build_outputs(self.paths)
        return {p["id"]: p for p in doc["payloads"]}, json.loads(self.paths.icons.read_text())["icons"]

    def test_icons_are_hosted_here_and_found_in_each_repo(self):
        counts = icons.icons(self.paths, self.http(), open_repo=FakeRepo)
        self.assertEqual(
            counts, {"with_icon": 4, "without_icon": 1, "upstream": 1, "auto": 1, "manual": 1, "fallback": 1}
        )
        by_id, hosted = self.publish()

        # El catálogo apunta a nuestro icons.json, no al del original.
        doc = json.loads(self.paths.payloads.read_text())
        self.assertEqual(doc["icons_url"], "icons.json")
        # El icono del original se copia tal cual y conserva su clave (caché de Payload Manager).
        self.assertEqual(by_id["cool"]["icon_key"], self.upstream_key)
        self.assertEqual(hosted[self.upstream_key], self.upstream_icon)
        # Sin icono en el original: se usa el del repo del payload, no su banner.
        self.assertEqual(decode(hosted[by_id["found"]["icon_key"]]).size, (128, 128))
        state = util.read_json(self.paths.icon_state, {})
        self.assertEqual(state["github.com/f/found"]["path"], "assets/icon0.png")
        # overrides.toml gana a lo que haya en el repo; `icon = false` lo quita.
        self.assertEqual(state["github.com/m/manual"]["origin"], "manual")
        self.assertNotIn("icon_key", by_id["nopic"])  # icon = false respeta la exclusión manual
        self.assertEqual(state["codeberg.org/b/bare"]["origin"], "fallback")
        self.assertIn("icon_key", by_id["bare"])  # categoría genérica, no logo inventado
        # icons.json solo lleva lo que el catálogo usa y cumple los límites.
        self.assertEqual(set(hosted), {p["icon_key"] for p in by_id.values() if "icon_key" in p})
        self.assertTrue(all(icons.valid_icon(v) for v in hosted.values()))
        self.assertNotIn("github.com/a/cool", FakeRepo.opened)  # con icono del original no se busca

    def test_repos_are_not_reopened_within_a_week_and_upstream_outage_keeps_copies(self):
        icons.icons(self.paths, self.http(), open_repo=FakeRepo)
        first = util.read_json(self.paths.icon_state, {})
        FakeRepo.opened = []
        icons.icons(self.paths, self.http(upstream_ok=False), open_repo=FakeRepo)
        self.assertEqual(FakeRepo.opened, [])
        self.assertEqual(util.read_json(self.paths.icon_state, {}), first)
        self.assertIn(self.upstream_key, json.loads(self.paths.icons.read_text())["icons"])

    def test_recheck_after_a_week_picks_up_a_new_logo(self):
        icons.icons(self.paths, self.http(), open_repo=FakeRepo)
        checks = util.read_json(self.paths.icon_checks, {})
        util.write_json(self.paths.icon_checks, {k: "2000-01-01" for k in checks})
        FakeRepo.repos["codeberg.org/b/bare"]["logo.png"] = png(200, 200)
        icons.icons(self.paths, self.http(), open_repo=FakeRepo)
        self.assertEqual(util.read_json(self.paths.icon_state, {})["codeberg.org/b/bare"]["path"], "logo.png")

    STALE = "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4="

    def make_fallback_stale(self):
        """Deja a «bare» con un icono de categoría de una versión anterior del dibujo; devuelve el actual."""
        icons.icons(self.paths, self.http(), open_repo=FakeRepo)
        state = util.read_json(self.paths.icon_state, {})
        current = state["codeberg.org/b/bare"]
        state["codeberg.org/b/bare"] = {**current, "key": sha(self.STALE.encode())}
        util.write_json(self.paths.icon_state, state)
        store = json.loads(self.paths.icons.read_text())["icons"]
        util.write_json(self.paths.icons, {"icons": {**store, sha(self.STALE.encode()): self.STALE}})
        return current

    def test_category_icons_follow_the_current_drawing_without_reopening_repos(self):
        current = self.make_fallback_stale()  # aún dentro de la semana sin revisar el repo
        FakeRepo.opened = []
        icons.icons(self.paths, self.http(), open_repo=FakeRepo)
        self.assertEqual(FakeRepo.opened, [])
        self.assertEqual(util.read_json(self.paths.icon_state, {})["codeberg.org/b/bare"], current)
        self.assertNotIn(sha(self.STALE.encode()), json.loads(self.paths.icons.read_text())["icons"])

    def test_category_icon_is_redrawn_when_its_repo_lookup_fails(self):
        current = self.make_fallback_stale()
        util.write_json(self.paths.icon_checks, {})  # toca revisar el repo, y falla

        def broken_repo(key, _workdir):
            raise RuntimeError("temporarily unavailable")

        icons.icons(self.paths, self.http(), open_repo=broken_repo)
        self.assertEqual(util.read_json(self.paths.icon_state, {})["codeberg.org/b/bare"], current)

    def test_a_repo_icon_dropped_because_it_was_not_published_is_searched_again(self):
        # «found» no se publica en esta ejecución (p. ej. falla su primera sync):
        # build_outputs deja icons.json solo con lo publicado y su logo se cae.
        icons.icons(self.paths, self.http(), open_repo=FakeRepo)
        found = util.read_json(self.paths.icon_state, {})["github.com/f/found"]
        self.assertEqual(found["origin"], "auto")
        util.write_json(self.paths.state, {})
        outputs.build_outputs(self.paths)
        self.assertNotIn(found["key"], json.loads(self.paths.icons.read_text())["icons"])
        # El mismo día no se vuelve a abrir el repo y su estado no cambia; si se publica
        # entre tanto, sale con el icono de su categoría, nunca sin icono.
        FakeRepo.opened = []
        icons.icons(self.paths, self.http(), open_repo=FakeRepo)
        self.assertEqual(FakeRepo.opened, [])
        self.assertEqual(util.read_json(self.paths.icon_state, {})["github.com/f/found"], found)
        by_id, hosted = self.publish()
        self.assertEqual(by_id["found"]["icon_key"], sha(icons.category_fallback_icon(DEFAULT_CATEGORY).encode()))
        self.assertIn(by_id["found"]["icon_key"], hosted)
        # Otro día, dentro de la semana sin revisar repos, se vuelve a sacar de su repo.
        checks = util.read_json(self.paths.icon_checks, {})
        checks["github.com/f/found"] = "2000-01-01"
        util.write_json(self.paths.icon_checks, checks)
        with patch.object(icons, "ICON_RECHECK_DAYS", 10**6):
            icons.icons(self.paths, self.http(), open_repo=FakeRepo)
        self.assertEqual(FakeRepo.opened, ["github.com/f/found"])
        self.assertEqual(util.read_json(self.paths.icon_state, {})["github.com/f/found"], found)
        self.assertIn(found["key"], json.loads(self.paths.icons.read_text())["icons"])

    def test_failed_repo_lookups_are_backed_off_for_a_week(self):
        calls = []

        def broken_repo(key, _workdir):
            calls.append(key)
            raise RuntimeError("temporarily unavailable")

        icons.icons(self.paths, self.http(), open_repo=broken_repo)
        first_count = len(calls)
        self.assertGreater(first_count, 0)
        icons.icons(self.paths, self.http(), open_repo=broken_repo)
        self.assertEqual(len(calls), first_count)


class SlotLifecycleTests(DiscoverWorkspace):
    """Las reglas de `slots.merge` a lo largo de varias ejecuciones."""

    def add_override(self, text):
        self.base_overrides = self.paths.overrides.read_text()
        with open(self.paths.overrides, "a") as stream:
            stream.write("\n" + text + "\n")

    def remove_override(self):
        self.paths.overrides.write_text(self.base_overrides)

    def test_a_skip_for_an_unlisted_repo_registers_it_as_excluded_without_origin(self):
        self.add_override('["github.com/z/never"]\nskip = true')
        discover.discover(self.paths, self.http())
        slot = self.catalog()["github.com/z/never"]
        self.assertEqual((slot["status"], slot["seen_in"]), ("excluded", []))

    def test_removing_a_skip_does_not_bring_back_an_orphan_as_active(self):
        self.add_override('["github.com/z/never"]\nskip = true')
        discover.discover(self.paths, self.http())
        self.remove_override()
        discover.discover(self.paths, self.http())
        self.assertNotIn("github.com/z/never", self.catalog())

    def test_an_excluded_orphan_is_kept_while_its_skip_stays(self):
        # Como hsgod/ps5-fpsunlocker-gta6: lo listaba un origen, lo excluimos y el origen lo quitó.
        self.add_override('["github.com/b/extra"]\nskip = true')
        discover.discover(self.paths, self.http())
        discover.discover(self.paths, self.http(atlas={"payloads": []}))
        extra = self.catalog()["github.com/b/extra"]
        self.assertEqual((extra["status"], extra["seen_in"]), ("excluded", []))
        self.remove_override()
        discover.discover(self.paths, self.http(atlas={"payloads": []}))
        self.assertNotIn("github.com/b/extra", self.catalog())

    def test_an_active_orphan_is_kept(self):
        discover.discover(self.paths, self.http())
        discover.discover(self.paths, self.http(atlas={"payloads": []}))
        extra = self.catalog()["github.com/b/extra"]
        self.assertEqual((extra["status"], extra["seen_in"]), ("active", []))

    def test_an_orphan_drops_what_a_removed_override_set(self):
        self.add_override('["github.com/b/extra"]\nname = "Renamed"\ncategory = "Games"')
        discover.discover(self.paths, self.http())
        self.assertEqual(self.catalog()["github.com/b/extra"]["name"], "Renamed")
        discover.discover(self.paths, self.http(atlas={"payloads": []}))  # huérfana: la corrección sigue
        extra = self.catalog()["github.com/b/extra"]
        self.assertEqual((extra["name"], extra["category"]), ("Renamed", "Games"))
        self.remove_override()
        discover.discover(self.paths, self.http(atlas={"payloads": []}))
        extra = self.catalog()["github.com/b/extra"]
        self.assertEqual((extra["name"], extra["category"]), ("Extra", DEFAULT_CATEGORY))
        self.assertNotIn("overridden", extra)

    def test_an_orphan_from_an_older_catalog_keeps_its_corrected_values(self):
        self.add_override('["github.com/b/extra"]\nname = "Renamed"')
        discover.discover(self.paths, self.http())
        catalog = util.read_json(self.paths.catalog, {})
        for slot in catalog["sources"]:
            slot.pop("overridden", None)  # catálogo de antes de este campo
        util.write_json(self.paths.catalog, catalog)
        discover.discover(self.paths, self.http(atlas={"payloads": []}))
        self.assertNotIn("overridden", self.catalog()["github.com/b/extra"])
        self.remove_override()
        discover.discover(self.paths, self.http(atlas={"payloads": []}))
        self.assertEqual(self.catalog()["github.com/b/extra"]["name"], "Renamed")  # no se sabe el original

    def test_an_override_added_to_an_orphan_can_be_undone(self):
        discover.discover(self.paths, self.http())
        discover.discover(self.paths, self.http(atlas={"payloads": []}))  # huérfana, sin corrección
        self.add_override('["github.com/b/extra"]\nname = "Renamed"')
        discover.discover(self.paths, self.http(atlas={"payloads": []}))
        self.assertEqual(self.catalog()["github.com/b/extra"]["name"], "Renamed")
        self.remove_override()
        discover.discover(self.paths, self.http(atlas={"payloads": []}))
        self.assertEqual(self.catalog()["github.com/b/extra"]["name"], "Extra")

    def test_an_override_id_only_names_new_sources(self):
        discover.discover(self.paths, self.http())
        self.add_override('["github.com/b/extra"]\nid = "renamed-id"')
        discover.discover(self.paths, self.http())
        self.assertEqual(self.catalog()["github.com/b/extra"]["id"], "extra")  # el publicado no cambia
        new = {"payloads": [{"name": "Brand new", "source": "https://github.com/c/new"}]}
        self.add_override('["github.com/c/new"]\nid = "chosen"')
        discover.discover(self.paths, self.http(atlas=new))
        self.assertEqual(self.catalog()["github.com/c/new"]["id"], "chosen")


class PublishedSetTests(Workspace):
    """Un binario repetido se publica una vez y no entra en un bucle de subir y borrar."""

    def setUp(self):
        super().setUp()
        orig = {
            "payloads": [
                {"id": "vicetuner", "name": "ViceTuner", "source": "https://github.com/hsgod/vicetuner"},
                {"id": "old-name", "name": "old-name", "source": "https://github.com/hsgod/old-name"},
            ]
        }
        self.discover_with(orig)

    def http(self, version="v2.3.0", data=b"\x7fELF-vice"):
        # GitHub redirige el repo viejo al nuevo: las dos fuentes ven la misma release
        release = gh_release(version, [(f"ViceTuner_{version}.elf", data)])
        url = f"https://github.com/HSgod/ViceTuner/releases/download/{version}/ViceTuner_{version}.elf"
        release["assets"][0]["browser_download_url"] = url
        return FakeHttp(
            json_routes={
                "https://api.github.com/repos/hsgod/vicetuner/releases?per_page=30": [release],
                "https://api.github.com/repos/hsgod/old-name/releases?per_page=30": [json.loads(json.dumps(release))],
            },
            files={url: data},
        )

    def run_cycle(self, http, release):
        http.release = release
        report = run_sync(self.paths, http, publish=True)
        run_prune(self.paths, http, apply=True, grace_hours=0)
        return report

    def test_duplicate_binary_keeps_the_repo_that_hosts_it(self):
        sources = [
            {"id": "old", "key": "github.com/a/old", "status": "active", "seen_in": ["original", "atlas"]},
            {"id": "new", "key": "github.com/a/new", "status": "active", "seen_in": ["atlas"]},
        ]
        state = {
            "old": {"checksum": "x", "source_direct": "https://github.com/a/new/releases/download/v1/a.elf"},
            "new": {"checksum": "x", "source_direct": "https://github.com/a/new/releases/download/v1/a.elf"},
        }
        self.assertEqual(published.select(sources, state).duplicates, {"old": "new"})

    def test_the_duplicate_is_not_uploaded_again_after_prune_deletes_it(self):
        release = MemoryRelease()
        self.run_cycle(self.http(), release)  # 1ª vez: las dos son nuevas y se descargan en paralelo
        self.assertEqual(sorted(release.deleted), ["old-name_v2.3.0.elf"])
        self.assertEqual(self.published_ids(), ["vicetuner"])
        self.assertEqual(self.paths.sums.read_text().count("\n"), 1)
        uploads = list(release.uploads)
        for _ in range(3):
            report = self.run_cycle(self.http(), release)
            self.assertEqual(report["counts"]["unchanged"], 2)
        self.assertEqual(release.uploads, uploads)
        self.assertEqual(sorted(release.assets), ["vicetuner_v2.3.0.elf"])

    def test_a_new_version_of_the_same_binary_uploads_once(self):
        release = MemoryRelease()
        self.run_cycle(self.http(), release)
        before = len(release.uploads)
        self.run_cycle(self.http("v2.4.0", b"\x7fELF-vice-2"), release)
        self.run_cycle(self.http("v2.4.0", b"\x7fELF-vice-2"), release)
        # Las dos fuentes ven la versión nueva en la misma ejecución: como mucho se
        # sube una vez la copia repetida, y luego nunca más.
        self.assertLessEqual(len(release.uploads) - before, 2)
        self.assertIn("vicetuner_v2.4.0.elf", release.assets)
        self.assertNotIn("old-name_v2.4.0.elf", release.assets)

    def test_a_dropped_duplicate_is_uploaded_when_the_kept_source_changes_binary(self):
        release = MemoryRelease()
        self.run_cycle(self.http(), release)
        self.assertNotIn("old-name_v2.3.0.elf", release.assets)  # prune ya lo borró
        run_sync(self.paths, self.kept_changes_binary(release), publish=True)
        self.assertEqual(sorted(self.published_files()), ["old-name", "vicetuner"])
        for filename in self.published_files().values():
            self.assertIn(filename, release.assets)

    def kept_changes_binary(self, release):
        """Solo la fuente que se queda saca un binario nuevo: el viejo deja de ser duplicado."""
        http = self.http()
        new = gh_release("v2.4.0", [("ViceTuner_v2.4.0.elf", b"\x7fELF-vice-2")])
        http.json_routes["https://api.github.com/repos/hsgod/vicetuner/releases?per_page=30"] = [new]
        http.files[new["assets"][0]["browser_download_url"]] = b"\x7fELF-vice-2"
        http.release = release
        return http

    def published_files(self):
        return {p["id"]: p["filename"] for p in json.loads(self.paths.payloads.read_text())["payloads"]}

    def test_with_only_the_dropped_duplicate_is_still_uploaded_before_publishing(self):
        release = MemoryRelease()
        self.run_cycle(self.http(), release)
        run_sync(self.paths, self.kept_changes_binary(release), publish=True, only="vicetuner")
        self.assertEqual(sorted(self.published_files()), ["old-name", "vicetuner"])
        for filename in self.published_files().values():
            self.assertIn(filename, release.assets)

    def test_a_dropped_duplicate_that_cannot_be_uploaded_is_not_published(self):
        release = MemoryRelease()
        self.run_cycle(self.http(), release)
        http = self.kept_changes_binary(release)
        old_url = "https://github.com/HSgod/ViceTuner/releases/download/v2.3.0/ViceTuner_v2.3.0.elf"
        del http.files[old_url]  # la descarga del antiguo duplicado falla
        run_sync(self.paths, http, publish=True)
        self.assertEqual(self.published_files(), {"vicetuner": "vicetuner_v2.4.0.elf"})
        self.assertIn("vicetuner_v2.4.0.elf", release.assets)
        # En la siguiente ejecución, si ya se puede, se sube y se publica.
        run_sync(self.paths, self.kept_changes_binary(release), publish=True)
        self.assertEqual(sorted(self.published_files()), ["old-name", "vicetuner"])
        self.assertIn(self.published_files()["old-name"], release.assets)

    def test_a_published_payload_keeps_its_copy_when_its_file_is_gone_and_upstream_fails(self):
        release = MemoryRelease()
        self.run_cycle(self.http(), release)
        release.assets.pop("vicetuner_v2.3.0.elf")  # alguien lo borra a mano de la Release
        http = self.http()
        http.files.clear()  # y la descarga falla
        http.release = release
        run_sync(self.paths, http, publish=True)
        self.assertIn("vicetuner", util.read_json(self.paths.state, {}))
        self.assertEqual(list(self.published_files()), ["vicetuner"])

    def test_without_a_previous_catalog_nothing_is_forgotten(self):
        release = MemoryRelease()
        self.run_cycle(self.http(), release)
        release.assets.pop("vicetuner_v2.3.0.elf")
        self.paths.payloads.unlink()  # no se sabe qué estaba publicado
        http = self.http()
        http.files.clear()
        http.release = release
        sync.sync(self.paths, http, publish=True, release=release, issues=http.issues)
        self.assertIn("vicetuner", util.read_json(self.paths.state, {}))

    def test_forgetting_one_duplicate_rechecks_the_next_one_of_the_group(self):
        catalog = util.read_json(self.paths.catalog, {})
        old_name = next(slot for slot in catalog["sources"] if slot["id"] == "old-name")
        third = {**old_name, "id": "older-name", "key": "github.com/hsgod/older-name", "name": "older"}
        third["source"] = "https://github.com/hsgod/older-name/releases"
        catalog["sources"].append(third)
        util.write_json(self.paths.catalog, catalog)

        def http_for(kept_changes=False, old_download_ok=True):
            http = self.kept_changes_binary(release) if kept_changes else self.http()
            routes = http.json_routes
            routes["https://api.github.com/repos/hsgod/older-name/releases?per_page=30"] = json.loads(
                json.dumps(routes["https://api.github.com/repos/hsgod/old-name/releases?per_page=30"])
            )
            if not old_download_ok:
                http.files.pop("https://github.com/HSgod/ViceTuner/releases/download/v2.3.0/ViceTuner_v2.3.0.elf")
            http.release = release
            return http

        release = MemoryRelease()
        self.run_cycle(http_for(), release)
        self.assertEqual(sorted(release.deleted), ["old-name_v2.3.0.elf", "older-name_v2.3.0.elf"])
        run_sync(self.paths, http_for(kept_changes=True, old_download_ok=False), publish=True)
        self.assertEqual(list(self.published_files()), ["vicetuner"])
        for filename in self.published_files().values():
            self.assertIn(filename, release.assets)

    def test_a_changed_listing_of_the_same_binary_is_not_uploaded(self):
        release = MemoryRelease()
        self.run_cycle(self.http(), release)
        uploads = list(release.uploads)
        http = self.http()
        # El repo viejo vuelve a listar el mismo fichero con otro id (p. ej. el autor lo re-sube).
        http.json_routes["https://api.github.com/repos/hsgod/old-name/releases?per_page=30"][0]["assets"][0]["id"] = 99
        report = self.run_cycle(http, release)
        self.assertEqual(report["counts"]["updated"], 1)
        self.assertEqual(release.uploads, uploads)

    def test_the_duplicate_is_published_when_the_kept_source_goes_away(self):
        release = MemoryRelease()
        self.run_cycle(self.http(), release)
        catalog = util.read_json(self.paths.catalog, {})
        for slot in catalog["sources"]:
            if slot["id"] == "vicetuner":
                slot["status"] = "excluded"
        util.write_json(self.paths.catalog, catalog)
        self.run_cycle(self.http(), release)
        self.assertEqual(self.published_ids(), ["old-name"])
        self.assertIn("old-name_v2.3.0.elf", release.assets)


class GitHubApiHttp(Http):
    """La API de GitHub de la Release del mirror y de las issues, por URL."""

    def __init__(self, release_exists=True, assets=0):
        super().__init__(token="test-token")
        self.release_exists = release_exists
        self.assets = {f"a{i}.elf": {"id": i, "name": f"a{i}.elf", "size": 1} for i in range(assets)}
        self.log: list[tuple[str, str]] = []
        self.issue_error = None

    def get_json(self, url, use_cache=True):
        self.log.append(("GET", url))
        if url.endswith(f"/releases/tags/{RELEASE_TAG}"):
            if not self.release_exists:
                raise HttpError(404, url)
            return {"id": 1}
        if "/releases/1/assets?" in url:
            query = dict(p.split("=") for p in url.split("?", 1)[1].split("&"))
            size, page = int(query["per_page"]), int(query["page"])
            return list(self.assets.values())[(page - 1) * size : page * size]
        raise AssertionError(url)

    def request(self, method, url, data=None, headers=None, timeout=60):
        self.log.append((method, url))
        if isinstance(data, Path):
            payload = data.read_bytes()
            name = url.split("name=", 1)[1]
            digest = "sha256:" + sha(payload if name != "tampered.elf" else b"other")
            return 201, {}, json.dumps({"id": 7, "name": name, "size": len(payload), "digest": digest}).encode()
        if method == "POST" and url.endswith("/releases"):
            self.release_exists = True
            return 201, {}, b'{"id": 1}'
        if method == "POST" and url.endswith("/issues"):
            if self.issue_error:
                raise self.issue_error
            return 201, {}, b"{}"
        if method == "DELETE":
            return 204, {}, b""
        raise AssertionError(url)


class GitHubAdapterTests(unittest.TestCase):
    def test_load_creates_the_release_only_when_asked(self):
        http = GitHubApiHttp(release_exists=False)
        self.assertFalse(github.MirrorRelease(http).load(create=False))
        self.assertNotIn("POST", [m for m, _ in http.log])
        release = github.MirrorRelease(http)
        self.assertTrue(release.load(create=True))
        self.assertEqual(release.assets, {})

    def test_load_reads_every_page_of_assets(self):
        release = github.MirrorRelease(GitHubApiHttp(assets=github.ASSETS_PAGE + 5))
        release.load()
        self.assertEqual(len(release.assets), github.ASSETS_PAGE + 5)

    def test_upload_checks_name_size_and_digest(self):
        http = GitHubApiHttp()
        release = github.MirrorRelease(http)
        release.load()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "p.elf"
            path.write_bytes(b"\x7fELF")
            release.upload(path, "p.elf", sha(b"\x7fELF"))
            self.assertTrue(release.has("p.elf", 4, sha(b"\x7fELF")))
            self.assertFalse(release.has("p.elf", 4, sha(b"other")))
            with self.assertRaises(ValueError):
                release.upload(path, "tampered.elf", sha(b"\x7fELF"))
        self.assertIn(("POST", "https://uploads.github.com/repos/" + REPO + "/releases/1/assets?name=p.elf"), http.log)

    def test_delete_goes_by_name(self):
        http = GitHubApiHttp(assets=2)
        release = github.MirrorRelease(http)
        release.load()
        release.delete("a1.elf")
        self.assertEqual(list(release.assets), ["a0.elf"])
        self.assertEqual(http.log[-1], ("DELETE", f"https://api.github.com/repos/{REPO}/releases/assets/1"))

    def test_an_issue_that_cannot_be_opened_returns_false(self):
        http = GitHubApiHttp()
        self.assertTrue(github.Issues(http).open("t", "b"))
        http.issue_error = HttpError(403, "x", "issues permission required")
        self.assertFalse(github.Issues(http).open("t", "b"))


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_download_returns_size_and_sha256(self):
        with patch("mirror.http.urllib.request.urlopen", return_value=FakeResponse(b"x" * 70000)):
            size, digest = Http().download("https://dl/x", self.tmp / "x")
        self.assertEqual((size, digest), (70000, sha(b"x" * 70000)))
        self.assertEqual((self.tmp / "x").read_bytes(), b"x" * 70000)

    def test_download_over_the_limit_fails_without_retrying(self):
        with patch("mirror.http.urllib.request.urlopen", return_value=FakeResponse(b"x" * 100)) as open_url:
            with self.assertRaises(ValueError):
                Http(attempts=3).download("https://dl/x", self.tmp / "x", limit=50)
        self.assertEqual(open_url.call_count, 1)

    def test_download_retries_a_server_error(self):
        error = urllib.error.HTTPError("https://dl/x", 503, "busy", {}, io.BytesIO(b""))
        with (
            patch("mirror.http.urllib.request.urlopen", side_effect=[error, FakeResponse(b"ok")]),
            patch("mirror.http.time.sleep"),
            patch("mirror.http.random.uniform", return_value=0),
        ):
            self.assertEqual(Http(attempts=2).download("https://dl/x", self.tmp / "x")[0], 2)

    def test_download_retries_a_tls_cut_while_reading(self):
        class Cut(FakeResponse):
            def read(self, size=-1):
                raise ssl.SSLError(1, "[SSL: DECRYPTION_FAILED_OR_BAD_RECORD_MAC]")

        with (
            patch("mirror.http.urllib.request.urlopen", side_effect=[Cut(b""), FakeResponse(b"ok")]),
            patch("mirror.http.time.sleep"),
        ):
            self.assertEqual(Http(attempts=2).download("https://dl/x", self.tmp / "x")[0], 2)

    def test_a_server_error_whose_body_is_cut_is_still_retried(self):
        class Cut(io.BytesIO):
            def read(self, *_args):
                raise ConnectionResetError("reset")

        error = urllib.error.HTTPError("https://dl/x", 502, "Bad Gateway", {}, Cut())
        with (
            patch("mirror.http.urllib.request.urlopen", side_effect=[error, FakeResponse(b"ok")]),
            patch("mirror.http.time.sleep"),
            patch("mirror.http.random.uniform", return_value=0),
        ):
            self.assertEqual(Http(attempts=2).download("https://dl/x", self.tmp / "x")[0], 2)

    def test_download_does_not_retry_a_missing_file(self):
        error = urllib.error.HTTPError("https://dl/x", 404, "gone", {}, io.BytesIO(b""))
        with patch("mirror.http.urllib.request.urlopen", side_effect=error) as open_url:
            with self.assertRaises(HttpError) as ctx:
                Http(attempts=3).download("https://dl/x", self.tmp / "x")
        self.assertEqual((ctx.exception.status, open_url.call_count), (404, 1))


class ZipGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def archive(self, members, compression=zipfile.ZIP_STORED):
        path = self.tmp / "a.zip"
        with zipfile.ZipFile(path, "w", compression) as zf:
            for name, data in members.items():
                zf.writestr(name, data)
        return path

    def extract(self, path, wanted=None):
        return sync.extract_from_zip(path, wanted, self.tmp / "out")

    def test_extracts_the_only_elf_or_the_named_file(self):
        self.assertEqual(self.extract(self.archive({"dir/p.elf": b"\x7fELF", "readme.txt": b"hi"})), "dir/p.elf")
        self.assertEqual((self.tmp / "out").read_bytes(), b"\x7fELF")
        two = self.archive({"a.elf": b"a", "b.elf": b"b"})
        self.assertEqual(self.extract(two, "b.elf"), "b.elf")

    def test_needs_exactly_one_payload(self):
        with self.assertRaisesRegex(ValueError, "único payload"):
            self.extract(self.archive({"a.elf": b"a", "b.elf": b"b"}))
        with self.assertRaisesRegex(ValueError, "único payload"):
            self.extract(self.archive({"readme.txt": b"hi"}))

    def test_too_many_members(self):
        with patch.object(sync, "MAX_ZIP_MEMBERS", 2), self.assertRaisesRegex(ValueError, "demasiados"):
            self.extract(self.archive({f"{i}.txt": b"" for i in range(3)}))

    def test_too_much_in_total(self):
        with patch.object(sync, "MAX_ZIP_TOTAL", 10), self.assertRaisesRegex(ValueError, "en total"):
            self.extract(self.archive({"p.elf": b"x" * 11}))

    def test_absurd_compression_ratio(self):
        path = self.archive({"p.elf": b"\0" * 200000}, zipfile.ZIP_DEFLATED)
        with patch.object(sync, "MAX_ZIP_RATIO", 10), self.assertRaisesRegex(ValueError, "zip bomb"):
            self.extract(path)


class CliTests(unittest.TestCase):
    def test_generated_files_lists_what_the_workflow_commits(self):
        out = io.StringIO()
        with patch("sys.stdout", out):
            self.assertEqual(mirror_main(["generated-files"]), 0)
        listed = out.getvalue().split()
        for name in ("payloads.json", "icons.json", "README.md", "sources/catalog.json", "sources/retired.json"):
            self.assertIn(name, listed)
        self.assertNotIn("reports/sync-report.json", listed)


if __name__ == "__main__":
    unittest.main()
