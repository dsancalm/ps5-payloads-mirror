"""Qué se publica, decidido en un solo sitio para `sync`, `build_outputs` y `prune`: si cada uno
decidiera por su cuenta, un binario se subiría y borraría en bucle."""

from __future__ import annotations

from typing import NamedTuple

from . import util


class Selection(NamedTuple):
    slots: list[dict]  # las que se publican, en el orden del catálogo
    duplicates: dict[str, str]  # {id que no se publica: id que se queda}


def select(sources: list[dict], state: dict) -> Selection:
    """Las fuentes que se publican con su copia actual (`state`).

    De un grupo de duplicados se queda la fuente cuyo repo es el que aloja de
    verdad el fichero; si no, la que siguen más catálogos de origen."""
    with_copy = [s for s in sources if s.get("status") == "active" and state.get(s["id"])]
    by_checksum: dict[str, list[dict]] = {}
    for slot in with_copy:
        by_checksum.setdefault(state[slot["id"]]["checksum"], []).append(slot)

    def rank(slot):
        hosted_here = util.source_key(state[slot["id"]].get("source_direct")) == util.repo_key(slot["key"])
        return (not hosted_here, -len(slot.get("seen_in", [])), slot["key"])

    duplicates = {}
    for slots in by_checksum.values():
        keep, *rest = sorted(slots, key=rank)
        for slot in rest:
            duplicates[slot["id"]] = keep["id"]
    return Selection([s for s in with_copy if s["id"] not in duplicates], duplicates)
