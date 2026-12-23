"""El número y las notas de cada release del código salen de los títulos de los PR fusionados en `main`."""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import next_release  # noqa: E402


class NextReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        self.git("init", "-q", "-b", "main")
        self.commit("chore: inicio")
        self.git("remote", "add", "origin", ".")
        patcher = mock.patch("next_release.pr_title", return_value=None)  # commits directos, sin PR
        patcher.start()
        self.addCleanup(patcher.stop)

    def git(self, *args, author="Dioni"):
        config = ("-c", f"user.name={author}", "-c", "user.email=x@example.com", "-c", "commit.gpgsign=false")
        subprocess.run(["git", *config, *args], check=True, capture_output=True)

    def commit(self, title, path="scripts/a.py", author="Dioni"):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as file:
            file.write(title + "\n")
        self.git("add", ".")
        self.git("commit", "-q", "-m", title, author=author)

    def run_script(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            next_release.main("notas.md")
        version = out.getvalue().strip()
        return version, Path("notas.md").read_text(encoding="utf-8") if version else ""

    def test_first_release_ignores_the_payloads_tag(self):
        self.git("tag", "payloads-mirror")
        self.assertEqual(self.run_script()[0], next_release.FIRST)

    def test_bump_follows_the_biggest_change(self):
        self.git("tag", "v1.2.3")
        for title, expected in (
            ("docs: aclara el README", ""),
            ("fix: no repite avisos (#3)", "v1.2.4"),
            ("feat(sync): reintenta (#4)", "v1.3.0"),
            ("fix: otro arreglo", "v1.3.0"),
            ("feat!: cambia payloads.json", "v2.0.0"),
        ):
            self.commit(title)
            self.assertEqual(self.run_script()[0], expected, title)

    def test_payload_data_does_not_make_a_release(self):
        self.git("tag", "v1.0.0")
        self.commit("feat: añade un payload", path="sources/manual/additional.json")
        self.commit("fix: datos", path="payloads.json", author="github-actions[bot]")
        self.assertEqual(self.run_script()[0], "")

    def test_the_pr_title_wins_over_the_commit_title(self):
        # Con squash de un solo commit, GitHub deja en main el título del commit y no el del PR.
        self.git("tag", "v1.0.0")
        self.commit("Reintenta las descargas (#12)")
        with mock.patch("next_release.pr_title", return_value="feat: reintenta las descargas (#12)"):
            version, notes = self.run_script()
        self.assertEqual(version, "v1.1.0")
        self.assertIn("## Novedades\n\n- reintenta las descargas (#12)\n", notes)

    def test_a_rebased_pr_is_listed_once(self):
        self.git("tag", "v1.0.0")
        self.commit("uno")
        self.commit("dos")
        with mock.patch("next_release.pr_title", return_value="fix: algo (#3)"):
            self.assertEqual(self.run_script()[1].count("(#3)"), 1)

    def test_an_old_run_does_not_touch_the_draft(self):
        # Relanzar la ejecución de un commit viejo devolvería el borrador, o una versión ya publicada, a ese código.
        self.git("tag", "v1.0.0")
        self.commit("fix: uno")
        self.git("branch", "viejo")
        self.commit("datos", author="github-actions[bot]")
        self.checkout_like_actions("viejo")
        self.assertEqual(self.run_script()[0], "v1.0.1")
        self.git("checkout", "-q", "main")
        self.commit("fix: dos")
        self.checkout_like_actions("viejo")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.run_script()[0], "")

    def checkout_like_actions(self, revision):
        """actions/checkout deja `origin/main` en el commit de la ejecución, aunque main haya avanzado."""
        self.git("checkout", "-q", "--detach", revision)
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")

    def test_notes_keep_changes_without_a_type(self):
        # Un commit directo sin «tipo:» no sube la versión, pero tiene que verse en las notas.
        self.git("tag", "v1.0.0")
        self.commit("Fix naming")
        self.assertEqual(self.run_script()[0], "")
        self.commit("fix: algo")
        self.assertIn("## Otros cambios\n\n- Fix naming\n", self.run_script()[1])

    def test_counts_from_the_highest_version(self):
        for tag in ("v1.9.0", "v1.10.0", "v2.0.0-rc.1"):
            self.git("tag", tag)
        self.commit("fix: algo")
        self.assertEqual(self.run_script()[0], "v1.10.1")


if __name__ == "__main__":
    unittest.main()
