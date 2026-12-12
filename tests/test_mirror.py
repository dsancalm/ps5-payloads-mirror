"""Tests sin red: un cliente HTTP falso sustituye a GitHub y a los repos de origen."""

import hashlib
from datetime import datetime, timedelta, timezone
import io
import json
import random
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import mirror  # noqa: E402

# Las pruebas provocan avisos a propósito. Sin el prefijo "::warning::" GitHub
# Actions no los convierte en anotaciones del CI, que deben quedar para avisos reales.
_log = mirror.log
mirror.log = lambda *parts: _log(*(str(p).replace("::warning::", "aviso: ") for p in parts))

REPO_ROOT = Path(__file__).resolve().parents[1]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class FakeHttp(mirror.Http):
    """Sirve JSON y ficheros desde diccionarios y simula la Release propia."""

    def __init__(self, json_routes=None, text_routes=None, files=None):
        super().__init__(token="test-token")
        self.json_routes = json_routes or {}
        self.text_routes = text_routes or {}
        self.files = files or {}
        self.release_assets: dict[str, dict] = {}
        self.release_exists = False
        self.next_id = 1000
        self.posts: list[tuple[str, bytes]] = []
        self.deleted: list[int] = []

    def get_json(self, url, use_cache=True):
        self.calls += 1
        if url.endswith(f"/releases/tags/{mirror.RELEASE_TAG}"):
            if not self.release_exists:
                raise mirror.HttpError(404, url)
            return {"id": 1, "tag_name": mirror.RELEASE_TAG}
        if "/releases/1/assets" in url:
            return list(self.release_assets.values())
        if url not in self.json_routes:
            raise mirror.HttpError(404, url)
        value = self.json_routes[url]
        if isinstance(value, Exception):
            raise value
        return json.loads(json.dumps(value))

    def get_text(self, url):
        if url not in self.text_routes:
            raise mirror.HttpError(404, url)
        return self.text_routes[url]

    def download(self, url, dest, limit=mirror.MAX_DOWNLOAD):
        data = self.files[url]
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        return len(data), sha(data)

    def request(self, method, url, data=None, headers=None, timeout=60):
        self.calls += 1
        if method == "POST" and url.endswith("/releases"):
            self.release_exists = True
            return 201, {}, json.dumps({"id": 1, "tag_name": mirror.RELEASE_TAG}).encode()
        if method == "POST" and "uploads.github.com" in url:
            name = url.split("name=", 1)[1]
            self.next_id += 1
            asset = {"id": self.next_id, "name": name, "size": len(data), "state": "uploaded",
                     "digest": "sha256:" + sha(data), "download_count": 0}
            self.release_assets[name] = asset
            self.posts.append((name, data))
            return 201, {}, json.dumps(asset).encode()
        if method == "DELETE":
            asset_id = int(url.rsplit("/", 1)[1])
            self.deleted.append(asset_id)
            self.release_assets = {k: v for k, v in self.release_assets.items() if v["id"] != asset_id}
            return 204, {}, b""
        if method == "POST" and url.endswith("/issues"):
            self.posts.append(("issue", data))
            return 201, {}, b"{}"
        raise AssertionError(f"petición inesperada {method} {url}")


def gh_release(tag, assets, prerelease=False):
    return {"tag_name": tag, "published_at": "2026-12-01T10:00:00Z", "prerelease": prerelease,
            "draft": False,
            "assets": [{"id": i + 1, "name": n, "size": len(d), "updated_at": "2026-12-01T10:00:00Z",
                        "digest": "sha256:" + sha(d),
                        "browser_download_url": f"https://dl.example/{tag}/{n}"}
                       for i, (n, d) in enumerate(assets)]}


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
            'hints = "https://raw/atlas.toml"\npriority = 3\nids_are_stable = true\n')
        (self.tmp / "sources" / "manual" / "overrides.toml").write_text(
            '["github.com/bad/pirate"]\nskip = true\nreason = "piratería"\n')
        self.paths = mirror.Paths(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class IdentityTests(unittest.TestCase):
    def test_source_key_normalizes(self):
        self.assertEqual(mirror.source_key("https://GitHub.com/Owner/Repo/releases"), "github.com/owner/repo")
        self.assertEqual(mirror.source_key("https://github.com/o/r.git"), "github.com/o/r")
        self.assertEqual(mirror.source_key("https://codeberg.org/a/b"), "codeberg.org/a/b")
        self.assertIsNone(mirror.source_key("https://raw.githubusercontent.com/a/b/main/x.json"))
        self.assertIsNone(mirror.source_key("not a url"))

    def test_slug_matches_payload_manager_charset(self):
        self.assertEqual(mirror.slug("Disk Space Analyzer"), "disk-space-analyzer")
        self.assertEqual(mirror.slug("..ps5_tool!!"), "ps5_tool")
        self.assertRegex(mirror.slug("Ñandú v2.0"), r"^[a-z0-9._-]+$")

    def test_hint_regex_follows_version(self):
        rx = mirror.hint_regex("ps5upload-13.1.20.elf", "v13.1.20")
        self.assertTrue(rx.match("ps5upload-13.1.23.elf"))
        self.assertFalse(rx.match("ps5upload-13.1.23.zip"))


class PickAssetTests(unittest.TestCase):
    slot = {"key": "github.com/someone/coolpayload", "name": "coolpayload", "hints": []}

    def names(self, *names):
        return [{"name": n, "browser_download_url": "u/" + n} for n in names]

    def test_prefers_ps5_elf_over_ps4_and_helpers(self):
        assets = self.names("coolpayload-ps4.elf", "coolpayload-ps5.elf", "coolpayload-helper.elf", "src.tar.gz")
        self.assertEqual(mirror.pick_asset(assets, self.slot)["name"], "coolpayload-ps5.elf")

    def test_asset_pattern_wins_and_can_fail(self):
        slot = dict(self.slot, asset_pattern=r"^special\.elf$")
        self.assertEqual(mirror.pick_asset(self.names("a.elf", "special.elf"), slot)["name"], "special.elf")
        self.assertIsNone(mirror.pick_asset(self.names("a.elf"), slot))

    def test_previous_asset_name_is_followed_across_versions(self):
        assets = self.names("other-ps5.elf", "cool-1.3.elf")
        picked = mirror.pick_asset(assets, self.slot, previous_asset="cool-1.2.elf", previous_version="v1.2")
        self.assertEqual(picked["name"], "cool-1.3.elf")

    def test_no_payload_files(self):
        self.assertIsNone(mirror.pick_asset(self.names("README.md", "source.tar.gz"), self.slot))


class DiscoverTests(Workspace):
    def http(self, orig=None, atlas=None):
        orig = orig if orig is not None else {"payloads": [
            {"id": "cool", "name": "Cool", "source": "https://github.com/A/Cool/releases",
             "source_direct": "https://github.com/A/Cool/releases/download/v1/cool-v1.elf",
             "version": "v1", "description": "desde el original", "category": "Loaders", "icon_key": "abc"},
        ]}
        atlas = atlas if atlas is not None else {"payloads": [
            {"id": "cool", "name": "Cool atlas", "source": "https://github.com/a/cool",
             "url": "https://github.com/a/cool/releases/download/v1/cool-v1.elf", "description": "atlas"},
            {"id": "extra", "name": "Extra", "source": "https://github.com/b/extra",
             "url": "https://github.com/b/extra/releases/download/v2/extra.elf"},
            {"id": "pirate", "name": "Pirate", "source": "https://github.com/bad/pirate"},
        ]}
        return FakeHttp(json_routes={"https://raw/orig.json": orig, "https://raw/atlas.json": atlas},
                        text_routes={"https://raw/atlas.toml":
                                     '["https://github.com/b/extra"]\nasset_pattern = "^extra"\n'
                                     'track_prerelease = true\n'})

    def catalog(self):
        return {s["key"]: s for s in json.loads(self.paths.catalog.read_text())["sources"]}

    def test_merge_priority_dedupe_and_exclusions(self):
        result = mirror.discover(self.paths, self.http())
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
        self.assertEqual(extra["category"], mirror.DEFAULT_CATEGORY)
        self.assertEqual(cat["github.com/bad/pirate"]["status"], "excluded")

    def test_ids_never_change_once_assigned(self):
        mirror.discover(self.paths, self.http())
        first = {k: v["id"] for k, v in self.catalog().items()}
        renamed = {"payloads": [{"id": "cool-renamed", "name": "Cool 2", "source": "https://github.com/a/cool"}]}
        mirror.discover(self.paths, self.http(orig=renamed))
        self.assertEqual(self.catalog()["github.com/a/cool"]["id"], first["github.com/a/cool"])

    def test_new_sources_open_one_issue_but_not_on_first_run(self):
        http = self.http()
        mirror.discover(self.paths, http, open_issue=True)
        self.assertEqual([p for p in http.posts if p[0] == "issue"], [])
        atlas = {"payloads": [{"name": "Brand new", "source": "https://github.com/c/new"},
                              {"name": "Another", "source": "https://github.com/d/another"}]}
        http2 = self.http(atlas=atlas)
        result = mirror.discover(self.paths, http2, open_issue=True)
        self.assertEqual(sorted(result["new"]), ["github.com/c/new", "github.com/d/another"])
        issues = [json.loads(p[1]) for p in http2.posts if p[0] == "issue"]
        self.assertEqual(len(issues), 1)
        self.assertIn("(2)", issues[0]["title"])
        # lo que ya conocíamos de atlas sigue aunque atlas lo quite
        self.assertIn("github.com/b/extra", self.catalog())

    def test_failed_or_shrunk_upstream_keeps_previous_snapshot(self):
        big = {"payloads": [{"name": f"p{i}", "source": f"https://github.com/o/p{i}"} for i in range(20)]}
        mirror.discover(self.paths, self.http(atlas=big))
        small = {"payloads": big["payloads"][:5]}
        mirror.discover(self.paths, self.http(atlas=small))
        self.assertEqual(sum(1 for k in self.catalog() if k.startswith("github.com/o/")), 20)
        report = json.loads(self.paths.catalog.read_text())["upstreams"]
        self.assertEqual(report[1]["status"], "shrunk")
        mirror.discover(self.paths, self.http(atlas=mirror.HttpError(500, "x")))
        self.assertEqual(sum(1 for k in self.catalog() if k.startswith("github.com/o/")), 20)

    def test_unchanged_discover_keeps_generated_timestamp(self):
        mirror.discover(self.paths, self.http())
        first = self.paths.catalog.read_text()
        mirror.discover(self.paths, self.http())
        self.assertEqual(self.paths.catalog.read_text(), first)

    def test_id_collisions_get_owner_suffix(self):
        atlas = {"payloads": [{"name": "ftpsrv", "source": "https://github.com/one/ftpsrv"},
                              {"name": "ftpsrv", "source": "https://github.com/two/ftpsrv"}]}
        mirror.discover(self.paths, self.http(orig={"payloads": []}, atlas=atlas))
        ids = sorted(s["id"] for s in self.catalog().values())
        self.assertIn("ftpsrv", ids)
        self.assertIn("ftpsrv-two", ids)


    def test_same_name_from_different_repos_gets_author(self):
        atlas = {"payloads": [
            {"id": "ps5-tailscale", "name": "ps5-tailscale", "source": "https://github.com/holdmysocks/ps5-tailscale"},
            {"id": "ps5-tailscale-2", "name": "ps5-tailscale", "source": "https://github.com/neokuze/ps5-tailscale",
             "author": "neokuze"},
            {"id": "solo", "name": "Solo", "source": "https://github.com/s/solo"},
            {"name": "ps5-tailscale", "source": "https://github.com/bad/pirate"},  # excluida: no cuenta
        ]}
        for _ in range(2):  # una segunda pasada no vuelve a añadir el autor
            mirror.discover(self.paths, self.http(orig={"payloads": []}, atlas=atlas))
            cat = self.catalog()
            self.assertEqual(cat["github.com/holdmysocks/ps5-tailscale"]["name"], "ps5-tailscale (holdmysocks)")
            self.assertEqual(cat["github.com/neokuze/ps5-tailscale"]["name"], "ps5-tailscale (neokuze)")
            self.assertEqual(cat["github.com/s/solo"]["name"], "Solo")
            self.assertEqual(cat["github.com/bad/pirate"]["name"], "ps5-tailscale")
        # el id no cambia: sale del nombre de origen
        self.assertEqual(cat["github.com/holdmysocks/ps5-tailscale"]["id"], "ps5-tailscale")
        self.assertEqual(cat["github.com/neokuze/ps5-tailscale"]["id"], "ps5-tailscale-2")

    def test_renamed_repo_carried_over_keeps_its_suffix_once(self):
        both = {"payloads": [{"name": "Tool", "source": "https://github.com/a/tool"},
                             {"name": "Tool", "source": "https://github.com/b/tool"}]}
        mirror.discover(self.paths, self.http(orig={"payloads": []}, atlas=both))
        # b/tool desaparece de los orígenes pero se conserva con su nombre ya distinguido
        mirror.discover(self.paths, self.http(orig={"payloads": []}, atlas={"payloads": both["payloads"][:1]}))
        self.assertEqual(self.catalog()["github.com/b/tool"]["name"], "Tool (b)")
        # a/tool ya no choca con nadie: vuelve a su nombre de origen
        self.assertEqual(self.catalog()["github.com/a/tool"]["name"], "Tool")


class FallbackUpstreamTests(DiscoverTests):
    """Origen de reserva (pldmgr-manifest): solo lo que nadie más tiene y con menos de 15 días."""

    NOW = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)

    def setUp(self):
        super().setUp()
        with open(self.tmp / "sources" / "upstreams.toml", "a") as stream:
            stream.write('\n[[upstream]]\nname = "john"\nlabel = "johninnl"\ncatalog = "https://raw/john.json"\n'
                         'priority = 4\nids_are_stable = true\nfallback = true\nmax_age_days = 15\n')
        self.now = self.NOW
        self._now_utc = mirror.now_utc
        mirror.now_utc = lambda: self.now

    def tearDown(self):
        mirror.now_utc = self._now_utc
        super().tearDown()

    def john(self, *entries):
        return {"payloads": [
            {"id": slug, "name": name, "source": f"https://github.com/{repo}/releases",
             "last_update": updated, "checksum": checksum or sha(slug.encode()), "description": "de john"}
            for slug, name, repo, updated, checksum in entries]}

    def run_discover(self, john, **kw):
        http = self.http(**kw)
        http.json_routes["https://raw/john.json"] = john
        return mirror.discover(self.paths, http)

    def test_only_recent_payloads_nobody_else_has(self):
        self.run_discover(self.john(
            ("fresh", "Fresh", "j/fresh", "2026-12-01T10:00:00+08:00", None),
            ("old", "Old", "j/old", "2026-11-20", None),  # 22 días: abandonado
            ("cool-j", "Cool de john", "a/cool", "2026-12-11", None),  # ya está en el original
        ))
        cat = self.catalog()
        self.assertIn("github.com/j/fresh", cat)
        self.assertEqual(cat["github.com/j/fresh"]["seen_in"], ["johninnl"])
        self.assertNotIn("github.com/j/old", cat)
        cool = cat["github.com/a/cool"]
        self.assertEqual(cool["seen_in"], ["original", "atlas"])  # no se coge nada de john
        self.assertEqual(cool["name"], "Cool")

    def test_expired_or_vanished_payloads_are_removed(self):
        recent = ("fresh", "Fresh", "j/fresh", "2026-12-01", None)
        self.run_discover(self.john(recent))
        self.assertIn("github.com/j/fresh", self.catalog())
        self.now = self.NOW + timedelta(days=5)  # 16 días desde su last_update
        self.run_discover(self.john(recent))
        self.assertNotIn("github.com/j/fresh", self.catalog())
        self.now = self.NOW
        self.run_discover(self.john(recent))
        self.run_discover(self.john())  # john deja de listarlo
        self.assertNotIn("github.com/j/fresh", self.catalog())
        self.assertIn("github.com/b/extra", self.catalog())  # lo de atlas no se toca

    def test_payload_adopted_by_another_source_is_kept_after_expiring(self):
        recent = ("fresh", "Fresh", "j/fresh", "2026-12-01", None)
        self.run_discover(self.john(recent))
        atlas = {"payloads": [{"name": "Fresh atlas", "source": "https://github.com/j/fresh"}]}
        self.run_discover(self.john(recent), atlas=atlas)
        self.assertEqual(self.catalog()["github.com/j/fresh"]["seen_in"], ["atlas"])
        self.now = self.NOW + timedelta(days=60)
        self.run_discover(self.john(recent), atlas={"payloads": []})
        self.assertIn("github.com/j/fresh", self.catalog())  # se conserva como el resto de atlas

    def test_same_binary_under_a_renamed_repo_is_not_taken(self):
        self.run_discover(self.john())
        cool = self.catalog()["github.com/a/cool"]
        self.paths.state.write_text(json.dumps({cool["id"]: {"checksum": "c" * 64}}))
        self.run_discover(self.john(("cool2", "Cool renamed", "a/cool-renamed", "2026-12-10", "C" * 64)))
        self.assertNotIn("github.com/a/cool-renamed", self.catalog())

    def test_override_does_not_keep_an_expired_payload_alive(self):
        with open(self.paths.overrides, "a") as stream:
            stream.write('\n["github.com/j/fresh"]\nid = "fresh-fixed"\nname = "Fresh fijo"\n')
        recent = ("fresh", "Fresh", "j/fresh", "2026-12-01", None)
        self.run_discover(self.john(recent))
        self.assertEqual(self.catalog()["github.com/j/fresh"]["name"], "Fresh fijo")
        self.now = self.NOW + timedelta(days=30)
        self.run_discover(self.john(recent))
        self.assertNotIn("github.com/j/fresh", self.catalog())
        self.run_discover(self.john(recent))  # tampoco vuelve en la ejecución siguiente
        self.assertNotIn("github.com/j/fresh", self.catalog())

    def test_future_dates_and_bad_checksums(self):
        john = self.john(("future", "Future", "j/future", "2026-12-20", None),
                         ("fresh", "Fresh", "j/fresh", "2026-12-10", None))
        john["payloads"].append({"name": "Raro", "source": "https://github.com/j/raro",
                                 "last_update": "2026-12-10", "checksum": 1234})
        self.run_discover(john)
        cat = self.catalog()
        self.assertNotIn("github.com/j/future", cat)
        self.assertIn("github.com/j/fresh", cat)
        self.assertIn("github.com/j/raro", cat)  # el checksum raro no tumba el origen

    def test_duplicate_binary_never_keeps_the_fallback_copy(self):
        sources = [
            {"id": "orig", "key": "github.com/a/old", "status": "active", "seen_in": ["original"]},
            {"id": "john", "key": "github.com/a/new", "status": "active", "seen_in": ["johninnl"]},
        ]
        state = {"orig": {"checksum": "x", "source_direct": "https://github.com/a/new/releases/download/v1/a.elf"},
                 "john": {"checksum": "x", "source_direct": "https://github.com/a/new/releases/download/v1/a.elf"}}
        self.assertEqual(mirror.duplicate_slots(sources, state, {"johninnl"}), {"john": "orig"})
        self.assertEqual(mirror.duplicate_slots(sources, state), {"orig": "john"})  # sin reserva: gana el anfitrión

    def test_unparseable_date_is_treated_as_abandoned(self):
        self.assertFalse(mirror.is_recent("ayer", 15, self.NOW))
        self.assertFalse(mirror.is_recent(None, 15, self.NOW))
        self.assertTrue(mirror.is_recent("2026-11-27", 15, self.NOW))  # justo 15 días
        self.assertFalse(mirror.is_recent("2026-11-26T23:00:00+00:00", 15, self.NOW))


class SyncTests(Workspace):
    def setup_catalog(self):
        orig = {"payloads": [
            {"id": "cool", "name": "Cool", "source": "https://github.com/a/cool/releases",
             "description": "Cool payload", "category": "Loaders"},
            {"id": "zipped", "name": "Zipped", "source": "https://codeberg.org/z/zipped",
             "extract_file": "inner.elf"},
            {"id": "broken", "name": "Broken", "source": "https://github.com/x/broken"},
        ]}
        http = FakeHttp(json_routes={"https://raw/orig.json": orig, "https://raw/atlas.json": {"payloads": []}})
        mirror.discover(self.paths, http)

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
        files = {a["browser_download_url"]: d for rel, pairs in
                 ((cool, [(f"cool-{cool_version}.elf", cool_bytes), ("cool-ps4.elf", b"x")]),
                  (zipped, [("zipped.zip", zip_bytes)]))
                 for a, (_, d) in zip(rel["assets"], pairs)}
        return FakeHttp(json_routes={
            "https://api.github.com/repos/a/cool/releases?per_page=30": [cool],
            "https://codeberg.org/api/v1/repos/z/zipped/releases?limit=30": [zipped],
        }, files=files)

    def test_dry_run_plans_without_writing(self):
        self.setup_catalog()
        http = self.make_http()
        report = mirror.sync(self.paths, http, publish=False)
        self.assertEqual(report["counts"]["planned"], 2)
        self.assertEqual(report["counts"]["failed"], 1)
        self.assertFalse(self.paths.payloads.exists())
        self.assertEqual(http.posts, [])

    def test_publish_then_unchanged_then_update_then_prune(self):
        self.setup_catalog()
        http = self.make_http()
        report = mirror.sync(self.paths, http, publish=True)
        self.assertEqual(report["counts"], {"unchanged": 0, "updated": 2, "planned": 0, "failed": 1, "excluded": 1})
        doc = json.loads(self.paths.payloads.read_text())
        by_id = {p["id"]: p for p in doc["payloads"]}
        self.assertEqual(by_id["cool"]["filename"], "cool_v1.0.elf")
        self.assertEqual(by_id["cool"]["checksum"], sha(b"\x7fELF-cool-1"))
        self.assertTrue(by_id["cool"]["url"].endswith("/releases/download/payloads-mirror/cool_v1.0.elf"))
        self.assertEqual(by_id["zipped"]["checksum"], sha(b"\x7fELF-zipped"))
        self.assertNotIn("broken", by_id)
        self.assertIn("cool_v1.0.elf", self.paths.sums.read_text())
        mirror.render(self.paths)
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
        http2.release_exists, http2.release_assets = True, http.release_assets
        report = mirror.sync(self.paths, http2, publish=True)
        self.assertEqual(report["counts"]["unchanged"], 2)
        self.assertEqual(http2.posts, [])

        # nueva versión: se sube la nueva y prune borra la vieja
        http3 = self.make_http(cool_version="v1.1", cool_bytes=b"\x7fELF-cool-2")
        http3.release_exists, http3.release_assets = True, dict(http.release_assets)
        mirror.sync(self.paths, http3, publish=True)
        self.assertIn("cool_v1.1.elf", http3.release_assets)
        # dentro del margen no se borra nada, solo se anota
        self.assertEqual(mirror.prune(self.paths, http3, apply=True), [])
        self.assertIn("cool_v1.0.elf", http3.release_assets)
        self.assertIn("cool_v1.0.elf", json.loads(self.paths.retired.read_text()))
        listed = mirror.prune(self.paths, http3, apply=False, grace_hours=0)
        self.assertEqual(listed, ["cool_v1.0.elf"])
        self.assertIn("cool_v1.0.elf", http3.release_assets)
        mirror.prune(self.paths, http3, apply=True, grace_hours=0)
        self.assertNotIn("cool_v1.0.elf", http3.release_assets)
        self.assertEqual(json.loads(self.paths.retired.read_text()), {})
        self.assertIn("cool_v1.0.elf", json.loads(self.paths.stats.read_text()))

    def test_reupload_with_same_version_gets_new_name(self):
        self.setup_catalog()
        http = self.make_http()
        mirror.sync(self.paths, http, publish=True, only="cool")
        http2 = self.make_http(cool_bytes=b"\x7fELF-cool-1-fixed")
        http2.release_exists, http2.release_assets = True, dict(http.release_assets)
        # el autor re-sube el fichero: cambia el id del asset
        cool = http2.json_routes["https://api.github.com/repos/a/cool/releases?per_page=30"][0]
        cool["assets"][0]["id"] = 99
        mirror.sync(self.paths, http2, publish=True, only="cool")
        state = mirror.read_json(self.paths.state, {})
        self.assertRegex(state["cool"]["filename"], r"^cool_v1\.0_[0-9a-f]{8}\.elf$")

    def test_digest_mismatch_is_rejected(self):
        self.setup_catalog()
        http = self.make_http()
        url = http.json_routes["https://api.github.com/repos/a/cool/releases?per_page=30"][0]["assets"][0]["browser_download_url"]
        http.files[url] = b"tampered"
        report = mirror.sync(self.paths, http, publish=True, only="cool")
        self.assertEqual(report["counts"]["failed"], 1)
        self.assertNotIn("cool_v1.0.elf", http.release_assets)

    def test_build_number_tag_is_published_as_date(self):
        self.setup_catalog()
        http = self.make_http(cool_version="48007192576")
        mirror.sync(self.paths, http, publish=True, only="cool")
        state = mirror.read_json(self.paths.state, {})
        self.assertEqual(state["cool"]["version"], "2026.12.01")
        self.assertEqual(state["cool"]["filename"], "cool_2026.12.01.elf")
        # una segunda pasada no lo vuelve a subir
        http2 = self.make_http(cool_version="48007192576")
        http2.release_exists, http2.release_assets = True, dict(http.release_assets)
        report = mirror.sync(self.paths, http2, publish=True, only="cool")
        self.assertEqual(report["counts"]["unchanged"], 1)
        self.assertEqual(http2.posts, [])

    def test_two_sources_with_the_same_binary_publish_once(self):
        orig = {"payloads": [
            {"id": "vicetuner", "name": "ViceTuner", "source": "https://github.com/hsgod/vicetuner"},
            {"id": "old-name", "name": "old-name", "source": "https://github.com/hsgod/old-name"},
        ]}
        mirror.discover(self.paths, FakeHttp(json_routes={"https://raw/orig.json": orig,
                                                          "https://raw/atlas.json": {"payloads": []}}))
        data = b"\x7fELF-vice"
        url = "https://github.com/HSgod/ViceTuner/releases/download/v2.3.0/ViceTuner_v2.3.0.elf"
        release = gh_release("v2.3.0", [("ViceTuner_v2.3.0.elf", data)])
        release["assets"][0]["browser_download_url"] = url
        # GitHub redirige el repo viejo al nuevo: las dos fuentes ven la misma release
        http = FakeHttp(json_routes={
            "https://api.github.com/repos/hsgod/vicetuner/releases?per_page=30": [release],
            "https://api.github.com/repos/hsgod/old-name/releases?per_page=30": [release],
        }, files={url: data})
        mirror.sync(self.paths, http, publish=True)
        ids = [p["id"] for p in json.loads(self.paths.payloads.read_text())["payloads"]]
        self.assertEqual(ids, ["vicetuner"])
        self.assertEqual(self.paths.sums.read_text().count("\n"), 1)

    def test_excluded_sources_are_never_synced(self):
        orig = {"payloads": [{"name": "Pirate", "source": "https://github.com/bad/pirate"}]}
        mirror.discover(self.paths, FakeHttp(json_routes={"https://raw/orig.json": orig,
                                                          "https://raw/atlas.json": {"payloads": []}}))
        report = mirror.sync(self.paths, FakeHttp(), publish=False)
        self.assertEqual(report["counts"]["excluded"], 1)


class ReleaseChoiceTests(unittest.TestCase):
    def test_skips_drafts_and_prereleases_unless_tracked(self):
        url = "https://api.github.com/repos/o/r/releases?per_page=30"
        releases = [{"tag_name": "v3", "draft": True}, {"tag_name": "v2-beta", "prerelease": True},
                    {"tag_name": "v1"}]
        http = FakeHttp(json_routes={url: releases})
        self.assertEqual(mirror.latest_release(http, "github.com/o/r", False)["tag_name"], "v1")
        self.assertEqual(mirror.latest_release(http, "github.com/o/r", True)["tag_name"], "v2-beta")
        only_pre = FakeHttp(json_routes={url: releases[:2]})
        with self.assertRaisesRegex(LookupError, "pre-releases"):
            mirror.latest_release(only_pre, "github.com/o/r", False)


class VersionTests(unittest.TestCase):
    rel = {"tag_name": "48007192576", "name": "Nightly build", "published_at": "2026-12-08T07:05:20Z"}

    def test_auto_uses_tag_unless_it_is_a_build_number(self):
        self.assertEqual(mirror.release_version(dict(self.rel, tag_name="v1.2"), {}), "v1.2")
        self.assertEqual(mirror.release_version(dict(self.rel, tag_name="20261208"), {}), "20261208")
        self.assertEqual(mirror.release_version(self.rel, {}), "2026.12.08")

    def test_version_from_override(self):
        self.assertEqual(mirror.release_version(self.rel, {"version_from": "tag"}), "48007192576")
        self.assertEqual(mirror.release_version(self.rel, {"version_from": "name"}), "Nightly build")
        self.assertEqual(mirror.release_version(dict(self.rel, tag_name="v3"), {"version_from": "date"}),
                         "2026.12.08")
        with self.assertRaises(ValueError):
            mirror.release_version(self.rel, {"version_from": "otro"})


class RepoOverridesTests(unittest.TestCase):
    """Las correcciones reales de sources/manual/overrides.toml."""

    def test_known_duplicates_are_skipped(self):
        overrides = mirror.load_overrides(mirror.Paths(REPO_ROOT))
        self.assertTrue(overrides["github.com/hsgod/ps5-fpsunlocker-gta6"]["skip"])
        self.assertNotIn("github.com/hsgod/vicetuner", overrides)


class RenderTests(unittest.TestCase):
    def test_cell_escapes_pipes_and_truncates(self):
        self.assertEqual(mirror.cell("a | b\nc"), "a \\| b c")
        self.assertTrue(mirror.cell("x" * 300).endswith("…"))

    def test_replace_block_appends_missing_markers(self):
        out = mirror.replace_block("# T\n", "<!-- A -->", "<!-- B -->", "body")
        self.assertIn("<!-- A -->\nbody\n<!-- B -->", out)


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
    import base64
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
        files = ["docs/logo.png", "ps5/icon0.png", "Cool.png", "README.md", "assets/banner.png",
                 "docs/screenshot-1.png", "src/ui/icons/icon_close.png", "node_modules/x/logo.png",
                 "external/ps5-payload-sdk/samples/app/icon0.png", ".idea/icon.png"]
        # icon0 es el icono de app de PS5; el resto son de otros proyectos o no son iconos
        self.assertEqual(mirror.icon_candidates(files, "github.com/a/cool"),
                         ["ps5/icon0.png", "docs/logo.png", "Cool.png"])

    def test_page_urls_become_raw_image_urls(self):
        self.assertEqual(mirror.raw_image_url("https://github.com/quer3q/kraken-mount/blob/main/docs/logo.png"),
                         "https://raw.githubusercontent.com/quer3q/kraken-mount/main/docs/logo.png")
        self.assertEqual(mirror.raw_image_url("https://codeberg.org/a/b/src/branch/main/icon.png"),
                         "https://codeberg.org/a/b/raw/branch/main/icon.png")
        self.assertEqual(mirror.raw_image_url("https://example.com/i.png"), "https://example.com/i.png")


@needs_pillow
class IconImageTests(unittest.TestCase):
    def assert_payload_manager_icon(self, data):
        # límites de CUSTOM_REPOSITORIES.md de Payload Manager: si no se cumplen, rechaza el icons.json
        self.assertTrue(data.startswith(mirror.ICON_PREFIXES))
        self.assertLessEqual(len(data), 12288)

    def test_large_photo_is_shrunk_under_the_limit(self):
        data = mirror.image_to_icon(png(512, 512, noise=True))
        self.assert_payload_manager_icon(data)
        self.assertLessEqual(max(decode(data).size), 128)

    def test_transparency_stays_png(self):
        data = mirror.image_to_icon(png(256, 256, "RGBA"))
        self.assertTrue(data.startswith("data:image/png;base64,"))
        self.assertEqual(decode(data).mode, "RGBA")

    def test_webp_is_converted(self):
        buf = io.BytesIO()
        Image.new("RGB", (64, 64), (0, 0, 255)).save(buf, format="WEBP")
        self.assert_payload_manager_icon(mirror.image_to_icon(buf.getvalue()))

    def test_automatic_search_rejects_banners_and_favicons(self):
        for size in ((600, 100), (32, 32)):
            with self.assertRaises(ValueError):
                mirror.image_to_icon(png(*size), strict=True)
        self.assert_payload_manager_icon(mirror.image_to_icon(png(600, 100)))  # a mano sí vale

    def test_svg_is_kept_as_svg(self):
        svg = b'<?xml version="1.0"?>\n<!-- c -->\n<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">\n  <rect/>\n</svg>'
        data = mirror.image_to_icon(svg, strict=True)
        self.assertTrue(data.startswith("data:image/svg+xml;base64,"))
        with self.assertRaises(ValueError):
            mirror.image_to_icon(svg.replace(b"0 0 10 10", b"0 0 100 10"), strict=True)


@needs_pillow
class IconPipelineTests(Workspace):
    def setUp(self):
        super().setUp()
        with open(self.paths.overrides, "a", encoding="utf-8") as out:
            out.write('\n["github.com/m/manual"]\nicon = "https://github.com/m/manual/blob/main/docs/logo.png"\n'
                      '\n["github.com/n/nopic"]\nicon = false\n')
        self.upstream_icon = mirror.image_to_icon(png(128, 128))
        self.upstream_key = mirror.icon_key(self.upstream_icon)
        orig = {"payloads": [
            {"id": "cool", "name": "Cool", "source": "https://github.com/a/cool", "icon_key": self.upstream_key},
            {"id": "found", "name": "Found", "source": "https://github.com/f/found"},
            {"id": "manual", "name": "Manual", "source": "https://github.com/m/manual"},
            {"id": "nopic", "name": "Nopic", "source": "https://github.com/n/nopic"},
            {"id": "bare", "name": "Bare", "source": "https://codeberg.org/b/bare"},
        ]}
        mirror.discover(self.paths, FakeHttp(json_routes={"https://raw/orig.json": orig,
                                                          "https://raw/atlas.json": {"payloads": []}}))
        self.found_png = png(512, 512, "RGBA")
        FakeRepo.opened = []
        FakeRepo.repos = {
            "github.com/a/cool": {"icon0.png": png(256, 256)},
            "github.com/f/found": {"README.md": b"#", "assets/banner.png": png(900, 200),
                                   "assets/icon0.png": self.found_png},
            "github.com/m/manual": {"icon0.png": png(256, 256)},
            "github.com/n/nopic": {"icon0.png": png(256, 256)},
            "codeberg.org/b/bare": {"src/main.c": b"int main;"},
        }
        self.manual_png = png(300, 300, noise=True)

    def http(self, upstream_ok=True):
        routes = {"https://raw/orig-icons.json": {"icons": {self.upstream_key: self.upstream_icon,
                                                            "unused": self.upstream_icon}}}
        if not upstream_ok:
            routes = {"https://raw/orig-icons.json": mirror.HttpError(503, "https://raw/orig-icons.json")}
        return FakeHttp(json_routes=routes, files={
            "https://raw.githubusercontent.com/m/manual/main/docs/logo.png": self.manual_png})

    def publish(self):
        ids = [s["id"] for s in json.loads(self.paths.catalog.read_text())["sources"] if s["status"] == "active"]
        mirror.write_json(self.paths.state, {i: {"filename": f"{i}.elf", "source_direct": "https://x/" + i,
                                                 "version": "v1", "last_update": "2026-12-01", "checksum": sha(i.encode())}
                                             for i in ids})
        doc = mirror.build_outputs(self.paths)
        return {p["id"]: p for p in doc["payloads"]}, json.loads(self.paths.icons.read_text())["icons"]

    def test_icons_are_hosted_here_and_found_in_each_repo(self):
        counts = mirror.icons(self.paths, self.http(), open_repo=FakeRepo)
        self.assertEqual(counts, {"with_icon": 3, "without_icon": 2, "upstream": 1, "auto": 1, "manual": 1})
        by_id, hosted = self.publish()

        # El catálogo apunta a nuestro icons.json, no al del original.
        doc = json.loads(self.paths.payloads.read_text())
        self.assertEqual(doc["icons_url"], "icons.json")
        # El icono del original se copia tal cual y conserva su clave (caché de Payload Manager).
        self.assertEqual(by_id["cool"]["icon_key"], self.upstream_key)
        self.assertEqual(hosted[self.upstream_key], self.upstream_icon)
        # Sin icono en el original: se usa el del repo del payload, no su banner.
        self.assertEqual(decode(hosted[by_id["found"]["icon_key"]]).size, (128, 128))
        state = mirror.read_json(self.paths.icon_state, {})
        self.assertEqual(state["github.com/f/found"]["path"], "assets/icon0.png")
        # overrides.toml gana a lo que haya en el repo; `icon = false` lo quita.
        self.assertEqual(state["github.com/m/manual"]["origin"], "manual")
        self.assertNotIn("icon_key", by_id["nopic"])
        self.assertNotIn("icon_key", by_id["bare"])
        # icons.json solo lleva lo que el catálogo usa y cumple los límites.
        self.assertEqual(set(hosted), {p["icon_key"] for p in by_id.values() if "icon_key" in p})
        self.assertTrue(all(mirror.valid_icon(v) for v in hosted.values()))
        self.assertNotIn("github.com/a/cool", FakeRepo.opened)  # con icono del original no se busca

    def test_repos_are_not_reopened_within_a_week_and_upstream_outage_keeps_copies(self):
        mirror.icons(self.paths, self.http(), open_repo=FakeRepo)
        first = mirror.read_json(self.paths.icon_state, {})
        FakeRepo.opened = []
        mirror.icons(self.paths, self.http(upstream_ok=False), open_repo=FakeRepo)
        self.assertEqual(FakeRepo.opened, [])
        self.assertEqual(mirror.read_json(self.paths.icon_state, {}), first)
        self.assertIn(self.upstream_key, json.loads(self.paths.icons.read_text())["icons"])

    def test_recheck_after_a_week_picks_up_a_new_logo(self):
        mirror.icons(self.paths, self.http(), open_repo=FakeRepo)
        checks = mirror.read_json(self.paths.icon_checks, {})
        mirror.write_json(self.paths.icon_checks, {k: "2000-01-01" for k in checks})
        FakeRepo.repos["codeberg.org/b/bare"]["logo.png"] = png(200, 200)
        mirror.icons(self.paths, self.http(), open_repo=FakeRepo)
        self.assertEqual(mirror.read_json(self.paths.icon_state, {})["codeberg.org/b/bare"]["path"], "logo.png")


if __name__ == "__main__":
    unittest.main()
