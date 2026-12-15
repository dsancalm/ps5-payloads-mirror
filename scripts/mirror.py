#!/usr/bin/env python3
"""Compatibilidad CLI: implementación en el paquete `scripts/mirror/`."""

from mirror.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
