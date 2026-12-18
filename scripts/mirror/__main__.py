"""CLI del mirror: `python -m mirror <comando>` (con `PYTHONPATH=scripts`).

Pipeline (cada paso consume lo que deja el anterior):

    discover  catálogos de los repos de origen + sources/manual/ -> sources/catalog.json
    icons     iconos de los repos de origen, de cada repo de payload o de overrides.toml
              -> icons.json, sources/icon-state.json
    sync      sources/catalog.json + releases de cada autor -> Release propia,
              sources/state.json; con --publish, también payloads.json y SHA256SUMS
    prune     borra de la Release los ficheros que payloads.json ya no usa
              -> sources/retired.json
    render    payloads.json -> tabla de README.md (inglés) y README.es.md (español)
    health    mirror-health.json
    validate  comprueba payloads.json contra payloads.schema.json antes del commit

Solo usa la biblioteca estándar de Python 3.11+, salvo el paso `icons`, que
necesita Pillow para reducir las imágenes y `git` para leer los repos, y el paso
`validate`, que necesita jsonschema (ver requirements.txt).
"""

from __future__ import annotations

import argparse
import os
import sys

from . import discover as discover_mod
from . import github
from . import icons as icons_mod
from . import outputs as outputs_mod
from . import sync as sync_mod
from .http import Http
from .paths import Paths


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("discover", help="une los catálogos de origen en sources/catalog.json")
    p.add_argument("--issues", action="store_true", help="abre una issue con las fuentes nuevas")
    p = sub.add_parser("sync", help="descarga, verifica y publica")
    p.add_argument("--publish", action="store_true", help="sube a la Release y actualiza payloads.json")
    p.add_argument("--only", help="un solo payload (id, nombre o host/owner/repo)")
    sub.add_parser("icons", help="actualiza icons.json con los iconos de cada payload")
    sub.add_parser("render", help="regenera la tabla de los README (inglés y español)")
    p = sub.add_parser("prune", help="borra de la Release lo que el catálogo ya no usa")
    p.add_argument("--apply", action="store_true", help="borra de verdad (por defecto solo lista)")
    sub.add_parser("health", help="actualiza mirror-health.json")
    sub.add_parser("validate", help="comprueba payloads.json contra su esquema")
    sub.add_parser("generated-files", help="lista lo que genera el mirror (para commit-generated.sh)")
    args = parser.parse_args(argv)

    paths = Paths()
    if args.command == "generated-files":
        for path in paths.generated():
            print(path.relative_to(paths.root).as_posix())
        return 0
    http = Http(os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN"), paths.cache)
    if args.command == "discover":
        discover_mod.discover(paths, http, open_issue=args.issues)
        http.save_cache()
    elif args.command == "sync":
        report = sync_mod.sync(paths, http, publish=args.publish, only=args.only)
        if args.publish:
            outputs_mod.build_outputs(paths)
        if report["counts"]["failed"] and args.only:
            return 1
    elif args.command == "icons":
        icons_mod.icons(paths, http)
        http.save_cache()
    elif args.command == "render":
        outputs_mod.render(paths)
    elif args.command == "prune":
        outputs_mod.prune(paths, github.MirrorRelease(http), apply=args.apply)
    elif args.command == "health":
        outputs_mod.health(paths)
    elif args.command == "validate":
        return 1 if outputs_mod.validate(paths) else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
