"""Rutas del repositorio y constantes de configuración del mirror."""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPO = os.environ.get("GITHUB_REPOSITORY", "dsancalm/ps5-payloads-mirror")
RELEASE_TAG = "payloads-mirror"
DEFAULT_CATEGORY = "Utilities & Tools"
PAYLOAD_EXTS = (".elf", ".bin")
MAX_DOWNLOAD = 512 * 1024 * 1024  # límite de descarga de Payload Manager
SHRINK_RATIO = 0.7  # un catálogo de origen que pierde más del 30 % se ignora
SHRINK_FLOOR = 10
PRUNE_GRACE_HOURS = 24  # margen antes de borrar: raw.githubusercontent y la PS5 cachean el catálogo
HEALTH_REFRESH_DAYS = 7  # commit periódico: GitHub desactiva el cron tras 60 días sin actividad
SYNC_WORKERS = 8  # hilos en paralelo del paso sync (es I/O puro)
FAILURE_WARN_THRESHOLD = 3  # fallos seguidos antes de abrir una issue de aviso
USER_AGENT = "ps5-payloads-mirror (+https://github.com/" + REPO + ")"


class Paths:
    def __init__(self, root: Path = ROOT):
        self.root = root
        sources, cache = root / "sources", root / ".cache"
        self.upstreams = sources / "upstreams.toml"
        self.overrides = sources / "manual" / "overrides.toml"
        self.additional = sources / "manual" / "additional.json"
        self.snapshots = sources / "snapshots"
        self.catalog = sources / "catalog.json"
        self.state = sources / "state.json"
        self.icon_state = sources / "icon-state.json"
        self.licenses = sources / "licenses.json"
        self.retired = sources / "retired.json"
        self.failure_state = sources / "failure-state.json"
        self.payloads = root / "payloads.json"
        self.sums = root / "SHA256SUMS"
        self.readmes = {"en": root / "README.md", "es": root / "README.es.md"}
        self.notices = root / "THIRD-PARTY-NOTICES.md"
        self.health = root / "mirror-health.json"
        self.icons = root / "icons.json"
        self.sync_report = root / "reports" / "sync-report.json"  # efímero (no se publica): lo lee `health`
        self.cache = cache / "http-cache.json"
        self.icon_checks = cache / "icon-checks.json"
        self.downloads = cache / "downloads"

    def generated(self) -> list[Path]:
        """Lo que `scripts/commit-generated.sh` publica en su commit."""
        return [
            self.payloads,
            self.icons,
            *self.readmes.values(),
            self.notices,
            self.sums,
            self.health,
            self.retired,
            self.failure_state,
            self.catalog,
            self.state,
            self.icon_state,
            self.licenses,
            self.snapshots,
        ]
