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
SECTIONS = ("Cambios incompatibles", "Novedades", "Arreglos", "Otros cambios")
FOOTER = (
    "Esta release es del código del mirror. Los payloads están en la Release "
    f"[`{RELEASE_TAG}`](https://github.com/{REPO}/releases/tag/{RELEASE_TAG}), que se actualiza sola."
)


def run(*args: str) -> str:
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, text=True, encoding="utf-8").stdout


def last_tag() -> str | None:
    tags = run("git", "tag", "--sort=-v:refname", "--list", "v*").split()
    return next((tag for tag in tags if re.fullmatch(r"v\d+\.\d+\.\d+", tag)), None)


def commits(revisions: str, *paths: str) -> list[tuple[str, str]]:
    """SHA y título de los commits de `main` que no son del bot."""
    log = run("git", "log", "--first-parent", "--format=%H%x1f%an%x1f%s", revisions, "--", *paths)
    rows = [line.split("\x1f") for line in log.splitlines()]
    return [(sha, title) for sha, author, title in rows if author != BOT]


def pr_title(sha: str) -> str | None:
    """El título del PR que trajo el commit. No vale el del commit: con squash de un solo commit, GitHub no usa el del PR."""
    query = 'map(select(.merged_at and .base.ref == "main"))[0] | select(.) | "\\(.title) (#\\(.number))"'
    return run("gh", "api", f"repos/{REPO}/commits/{sha}/pulls", "--jq", query).strip() or None


def titles_since(tag: str) -> list[str]:
    """Un título por cambio de `main`: el del PR, o el del commit si se subió directo. Lo que solo toca `sources/`
    (altas y correcciones de payloads) no cuenta: lo publica el mirror sin esperar a una release."""
    titles = [pr_title(sha) or title for sha, title in commits(f"{tag}..HEAD", ".", ":!sources")]
    return list(dict.fromkeys(titles))  # con rebase, un PR deja varios commits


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
    # En Actions, checkout deja origin/main en el commit de la ejecución: hay que volver a pedirlo.
    run("git", "fetch", "--quiet", "--tags", "origin", "+main:refs/remotes/origin/main")
    if commits("HEAD..origin/main"):  # se ha relanzado una ejecución antigua
        print("main tiene cambios más nuevos: la versión la publica su ejecución.", file=sys.stderr)
        return
    tag = last_tag()
    release = next_release(tag, titles_since(tag)) if tag else (FIRST, "Primera release con número de versión.")
    if release:
        version, notes = release
        Path(notes_path).write_text(f"{notes}\n\n{FOOTER}\n", encoding="utf-8")
        print(version)


if __name__ == "__main__":
    main(sys.argv[1])
