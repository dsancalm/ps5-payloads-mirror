"""Qué se publica en `payloads.json` y qué no, decidido en un solo sitio.

`sync` lo consulta antes de subir nada, `build_outputs` lo escribe y `prune`
borra de la Release lo que se queda fuera. Si cada uno decidiera por su cuenta,
un binario que solo `build_outputs` descarta se subiría, se borraría y se
volvería a subir en bucle.

Se publica una fuente si está activa, tiene una copia en `sources/state.json` y
no es un duplicado: dos fuentes activas con exactamente el mismo binario (p. ej.
un repo renombrado que sigue en el catálogo con su nombre viejo) se publican una
sola vez.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import util


@dataclass
class Selection:
    slots: list[dict] = field(default_factory=list)  # las que se publican, en el orden del catálogo
    duplicates: dict[str, str] = field(default_factory=dict)  # {id que no se publica: id que se queda}


def select(sources: list[dict], state: dict) -> Selection:
    """Las fuentes que se publican con su copia actual (`state`).

    De un grupo de duplicados se queda la fuente cuyo repo es el que aloja de
    verdad el fichero; si no, la que siguen más catálogos de origen."""
    with_copy = [s for s in sources if s.get("status") == "active" and state.get(s["id"])]
    by_checksum: dict[str, list[dict]] = {}
    for slot in with_copy:
        by_checksum.setdefault(state[slot["id"]]["checksum"], []).append(slot)

    def rank(slot):
        hosted_here = util.source_key(state[slot["id"]].get("source_direct")) == slot["key"]
        return (not hosted_here, -len(slot.get("seen_in", [])), slot["key"])

    duplicates = {}
    for slots in by_checksum.values():
        keep, *rest = sorted(slots, key=rank)
        for slot in rest:
            duplicates[slot["id"]] = keep["id"]
    return Selection([s for s in with_copy if s["id"] not in duplicates], duplicates)
