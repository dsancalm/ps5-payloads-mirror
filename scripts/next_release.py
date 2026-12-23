#!/usr/bin/env python3
"""Calcula la próxima versión del código y escribe sus notas: `python scripts/next_release.py notas.md`.

Imprime el tag (`v1.2.3`), o nada si desde la última versión no hay ningún `feat`, `fix` ni cambio con `!`."""

import re
import subprocess
import sys
from pathlib import Path

from mirror.paths import RELEASE_TAG, REPO

FIRST = "v0.2.0"  # la versión que llevaba pyproject.toml antes de tener releases
BOT = "github-actions[bot]"  # los commits de datos del mirror
TITLE = re.compile(r"(?P<type>\w+)(?:\([^)]*\))?(?P<breaking>!)?: (?P<text>.+)")
MERGE = re.compile(r"Merge pull request (#\d+) from ")
SECTIONS = ("Cambios incompatibles", "Novedades", "Arreglos", "Otros cambios")
FOOTER = (
    "Esta release es del código del mirror. Los payloads están en la Release "
    f"[`{RELEASE_TAG}`](https://github.com/{REPO}/releases/tag/{RELEASE_TAG}), que se actualiza sola."
)


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True, encoding="utf-8").stdout


def last_tag() -> str | None:
    tags = git("tag", "--merged", "HEAD", "--sort=-v:refname", "--list", "v*").split()
    return next((tag for tag in tags if re.fullmatch(r"v\d+\.\d+\.\d+", tag)), None)


def titles_since(tag: str) -> list[str]:
    """Un título por cambio de `main`: el del PR, o el del commit si se subió directo. Lo que solo toca `sources/`
    (altas y correcciones de payloads) no cuenta: lo publica el mirror sin esperar a una release."""
    log = git("log", "--first-parent", "--format=%an%x1f%s%x1f%b%x1e", f"{tag}..HEAD", "--", ".", ":!sources")
    titles = []
    for entry in log.split("\x1e")[:-1]:
        author, title, body = entry.strip("\n").split("\x1f")
        if author == BOT:
            continue
        merge = MERGE.match(title)
        if merge and body.strip():  # GitHub deja el título del PR en el cuerpo del merge
            title = f"{body.strip().splitlines()[0]} ({merge[1]})"
        titles.append(title)
    return titles


def next_release(tag: str, titles: list[str]) -> tuple[str, str] | None:
    sections: dict[str, list[str]] = {name: [] for name in SECTIONS}
    for title in titles:
        match = TITLE.fullmatch(title)
        kind = match["type"].lower() if match else ""
        if match and match["breaking"]:
            section = "Cambios incompatibles"
        else:
            section = {"feat": "Novedades", "fix": "Arreglos"}.get(kind, "Otros cambios")
        sections[section].append(match["text"] if match else title)
    major, minor, patch = map(int, tag[1:].split("."))
    if sections["Cambios incompatibles"]:
        version = f"v{major + 1}.0.0"
    elif sections["Novedades"]:
        version = f"v{major}.{minor + 1}.0"
    elif sections["Arreglos"]:
        version = f"v{major}.{minor}.{patch + 1}"
    else:
        return None
    blocks = [f"## {name}\n\n" + "\n".join(f"- {t}" for t in items) for name, items in sections.items() if items]
    return version, "\n\n".join(blocks)


def main(notes_path: str) -> None:
    tag = last_tag()
    release = next_release(tag, titles_since(tag)) if tag else (FIRST, "Primera release con número de versión.")
    if release:
        version, notes = release
        Path(notes_path).write_text(f"{notes}\n\n{FOOTER}\n", encoding="utf-8")
        print(version)


if __name__ == "__main__":
    main(sys.argv[1])
