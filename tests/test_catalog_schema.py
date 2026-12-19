"""El esquema publicado es válido y lo que genera `build_outputs` lo cumple; el `payloads.json`
del repo no se valida aquí: lo regenera el mirror y lo comprueba el paso `validate` antes de cada commit."""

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
        self.addCleanup(shutil.rmtree, self.tmp, True)
        shutil.copy(ROOT / "payloads.schema.json", self.tmp / "payloads.schema.json")
        self.paths = Paths(self.tmp)
        store = icons.IconStore(self.paths.icons)
        key = store.add(icons.category_fallback_icon("Games"))
        store.save([key])
        util.write_json(self.paths.icon_state, {"github.com/a/cool": {"origin": "fallback", "key": key}})
        cool = {"id": "cool", "key": "github.com/a/cool", "name": "Cool", "category": "Games", "author": "a"}
        cool |= {"source": "https://github.com/a/cool/releases", "status": "active"}
        util.write_json(self.paths.catalog, {"sources": [cool]})
        copy = {"version": "v1.0", "filename": "cool_v1.0.elf", "checksum": "a" * 64, "last_update": "2026-12-01"}
        copy["source_direct"] = "https://github.com/a/cool/releases/download/v1.0/cool.elf"
        util.write_json(self.paths.state, {"cool": copy})
        outputs.build_outputs(self.paths)
        self.catalog = json.loads(self.paths.payloads.read_text(encoding="utf-8"))

    def test_schema_is_valid_and_generated_catalog_conforms(self):
        jsonschema.Draft202012Validator.check_schema(self.schema)
        self.validator.validate(self.catalog)
        self.assertEqual(outputs.validate(self.paths), [])

    def test_forward_compatible_root_properties_are_allowed(self):
        # Payload Manager lee las claves que conoce y no rechaza las demás;
        # el esquema refleja ese contrato.
        extended = {**self.catalog, "future_metadata": {"vendor": "example"}}
        self.validator.validate(extended)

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
