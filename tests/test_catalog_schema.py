"""El esquema publicado es válido y lo que genera `build_outputs` lo cumple.

No se valida el `payloads.json` del repo: lo regenera el mirror cada 6 horas y
el paso `validate` lo comprueba antes de cada commit.
"""

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

try:
    import jsonschema
except ImportError:  # pragma: no cover - requirements.txt lo instala
    jsonschema = None

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from mirror import icons, outputs, util  # noqa: E402
from mirror.paths import Paths  # noqa: E402


@unittest.skipUnless(jsonschema, "instala requirements.txt para validar JSON Schema")
class CatalogSchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = json.loads((ROOT / "payloads.schema.json").read_text(encoding="utf-8"))
        cls.validator = jsonschema.Draft202012Validator(cls.schema, format_checker=jsonschema.FormatChecker())

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "sources").mkdir()
        shutil.copy(ROOT / "payloads.schema.json", self.tmp / "payloads.schema.json")
        (self.tmp / "sources" / "upstreams.toml").write_text("")
        self.paths = Paths(self.tmp)
        icon = icons.category_fallback_icon("Games")
        util.write_json(self.paths.icons, {"icons": {icons.icon_key(icon): icon}})
        util.write_json(
            self.paths.icon_state, {"github.com/a/cool": {"origin": "fallback", "key": icons.icon_key(icon)}}
        )
        util.write_json(
            self.paths.catalog,
            {
                "sources": [
                    {
                        "id": "cool",
                        "key": "github.com/a/cool",
                        "name": "Cool",
                        "source": "https://github.com/a/cool/releases",
                        "category": "Games",
                        "author": "a",
                        "status": "active",
                        "seen_in": ["original"],
                    }
                ]
            },
        )
        util.write_json(
            self.paths.state,
            {
                "cool": {
                    "id": "cool",
                    "version": "v1.0",
                    "filename": "cool_v1.0.elf",
                    "checksum": "a" * 64,
                    "size": 4,
                    "last_update": "2026-12-01",
                    "source_asset": "cool.elf",
                    "source_direct": "https://github.com/a/cool/releases/download/v1.0/cool.elf",
                }
            },
        )
        outputs.build_outputs(self.paths)
        self.catalog = json.loads(self.paths.payloads.read_text(encoding="utf-8"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_schema_is_valid_and_generated_catalog_conforms(self):
        jsonschema.Draft202012Validator.check_schema(self.schema)
        self.validator.validate(self.catalog)
        self.assertEqual(outputs.validate(self.paths), [])

    def test_schema_metadata_version_and_reference_are_present(self):
        self.assertEqual(self.catalog["version"], 1)
        self.assertEqual(self.catalog["schema"], self.schema["$id"])

    def test_forward_compatible_root_properties_are_allowed(self):
        # Payload Manager lee las claves que conoce y no rechaza las demás;
        # el esquema refleja ese contrato.
        extended = {**self.catalog, "future_metadata": {"vendor": "example"}}
        self.validator.validate(extended)

    def test_generated_payload_has_a_description(self):
        self.assertEqual(self.catalog["payloads"][0]["description"], "Community PS5 payload from a.")

    def test_validate_reports_broken_catalogs(self):
        self.catalog["payloads"][0]["checksum"] = "nope"
        self.catalog["payloads"][0]["icon_key"] = "missing"
        util.write_json(self.paths.payloads, self.catalog)
        errors = outputs.validate(self.paths)
        self.assertTrue(any("checksum" in e for e in errors))
        self.assertTrue(any("icon_key missing" in e for e in errors))

    def test_validate_accepts_an_empty_catalog(self):
        util.write_json(self.paths.payloads, {**self.catalog, "payloads": []})
        self.assertEqual(outputs.validate(self.paths), [])


if __name__ == "__main__":
    unittest.main()
