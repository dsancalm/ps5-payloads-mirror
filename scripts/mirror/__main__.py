"""CLI del mirror: `python scripts/mirror.py <comando>` (o `python -m mirror` con `PYTHONPATH=scripts`)."""

from __future__ import annotations

import argparse
import os

from . import discover as discover_mod
from . import github
from . import icons as icons_mod
from . import licenses as licenses_mod
from . import outputs as outputs_mod
from . import sync as sync_mod
from .http import Http
from .paths import Paths


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mirror unificado de payloads PS5.")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("discover", help="une los catálogos de origen en sources/catalog.json")
    p.add_argument("--issues", action="store_true", help="avisa de las fuentes nuevas en una issue")
    p = sub.add_parser("sync", help="descarga, verifica y publica")
    p.add_argument("--publish", action="store_true", help="sube a la Release y actualiza payloads.json")
    p.add_argument("--only", help="un solo payload (id, nombre o host/owner/repo)")
    sub.add_parser("icons", help="actualiza icons.json con los iconos de cada payload")
    p = sub.add_parser("licenses", help="apunta la licencia del repo de cada payload publicado")
    p.add_argument("--issues", action="store_true", help="abre una issue con los repos sin licencia clara")
    sub.add_parser("render", help="regenera las tablas de los README y de THIRD-PARTY-NOTICES.md")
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
    elif args.command == "licenses":
        licenses_mod.licenses(paths, http, open_issue=args.issues)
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
    raise SystemExit(main())
