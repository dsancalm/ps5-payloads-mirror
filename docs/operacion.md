# Fallos, avisos e iconos

## Payloads que fallan

El mirror revisa cada 6 horas la última release de cada fuente activa. Los fallos seguidos se guardan por `id` en `sources/failure-state.json`:

- A los **3 fallos seguidos**, `sync` abre una issue en este repositorio con el último error. Solo se abre una por racha; si GitHub no deja crearla, se reintenta en la siguiente ejecución.
- **Nunca se excluye ni se borra nada automáticamente.** Mientras falla, el payload sigue publicado con su última copia buena; esa es la razón de ser del mirror, sobre todo cuando el autor borra su repo.
- En cuanto vuelve a funcionar (o no hay nada nuevo que bajar), su contador se pone a cero. Si vuelve a fallar tres veces seguidas, se abre otra issue.
- Los errores pasajeros —límite de peticiones (429 o 403 de cuota), cortes de red, timeouts y HTTP 408, 500, 502, 503 y 504— no cuentan ni ponen el contador a cero.
- `mirror-health.json` indica en `sources_failing_repeatedly` cuántas fuentes llevan 3 fallos o más.

Si una fuente ha desaparecido para siempre o ya no interesa, exclúyela a mano en `sources/manual/overrides.toml` con `skip = true` y un `reason`. Al excluirla deja de publicarse y, 24 h después, `prune` borra su binario de la Release.

Las alertas se envían **solo como GitHub Issues**; no se usa webhook. El workflow necesita `issues: write`.

## Binarios duplicados

Si dos fuentes activas dan el mismo binario (mismo SHA-256; suele ser un repo renombrado que un origen sigue listando con el nombre viejo), se publica solo una: la del repo que aloja de verdad el fichero o, si no, la que siguen más catálogos. La otra no se sube ni sale en `payloads.json`; si llegan a la vez (dos fuentes nuevas o una versión nueva en ambas), se sube una vez y `prune` la borra pasadas 24 h. El log lo anota; si el duplicado no va a cambiar, añádelo a `overrides.toml` con `skip = true`.

## Validación antes de publicar

Si `sync` regeneró `payloads.json`, antes del commit `python scripts/mirror.py validate` lo comprueba contra [`payloads.schema.json`](../payloads.schema.json) y que todo `icon_key` exista en `icons.json`. Si algo falla no se hace el commit y `main` conserva el catálogo anterior (los binarios ya subidos sí quedan en la Release). Si menos del 95 % de los payloads tiene icono, solo avisa.

## Iconos

Sin logo válido, el payload lleva el icono de su categoría. En `overrides.toml`, `icon = "<url>"` pone otro e `icon = false` lo quita.

## Desarrollo

`pip install -e '.[dev]'` y `pre-commit install`; los términos están en [`CONTEXT.md`](../CONTEXT.md).
