"""Mirror unificado de payloads PS5.

Cada paso del pipeline es un módulo (`discover`, `icons`, `sync`, `outputs`);
se importan por su nombre: `from mirror import sync` y `sync.sync(...)`.
La CLI está en `__main__`.
"""
