# Fallos, avisos e iconos

## Payloads que fallan

Cada 6 horas el mirror mira la última release de cada fuente activa. Los fallos seguidos se apuntan por `id` en `sources/failure-state.json`:

- Con 3 fallos seguidos, `sync` abre una issue en este repo con el último error. Solo se abre una por racha. Si GitHub no deja crearla, se vuelve a intentar en la siguiente ejecución.
- `sync` no excluye ni borra nada. Mientras falla, el payload sigue publicado con su última copia buena hasta que la tarea diaria lo excluye (unos 7 u 8 días después de la issue). Para eso está el mirror, sobre todo cuando el autor borra su repo.
- En cuanto vuelve a funcionar (o no hay nada nuevo que bajar), el contador vuelve a cero. Si falla otras tres veces seguidas, se abre otra issue.
- Los errores pasajeros no cuentan ni ponen el contador a cero: límite de peticiones (429 o 403 de cuota), cortes de red, timeouts y HTTP 408, 500, 502, 503 y 504.
- En `mirror-health.json`, `sources_failing_repeatedly` dice cuántas fuentes llevan 3 fallos o más.

Una vez al día, el workflow `skip-failing.yml` repasa las issues abiertas de fallos repetidos. Solo mira las que abrió el propio mirror (`github-actions[bot]`):

- Si la issue lleva 7 días abierta y el payload ha vuelto a fallar después de esos 7 días (los errores pasajeros no cuentan), le pone `skip = true` en `sources/manual/overrides.toml`, con un `reason` que cita la issue, y la cierra. Deja de publicarse en la siguiente ejecución del mirror y `prune` borra su binario 24 h después.
- Si el payload ha vuelto a funcionar, cierra la issue sin excluirlo.
- Si ya está excluido o ya no está en el catálogo, solo cierra la issue.
- Si no han pasado 7 días, no toca nada.
- Si la corrección del payload ya tiene `skip = false` o un `reason` puestos a mano, no la toca y deja la issue abierta.

Para recuperar un payload excluido así, quita su `skip` de `overrides.toml`.

Si una fuente ha desaparecido para siempre o ya no interesa, también puedes excluirla a mano en `sources/manual/overrides.toml` con `skip = true` y un `reason`. Así deja de publicarse, y 24 h después `prune` borra su binario de la Release.

Los avisos solo llegan como issues de GitHub, no hay webhook. Por eso `mirror.yml` y `skip-failing.yml` necesitan `issues: write`.

## Binarios duplicados

Si dos fuentes activas dan el mismo binario (mismo SHA-256), se publica solo una. Suele ser un repo renombrado que un origen sigue listando con el nombre viejo. Se queda la del repo que aloja de verdad el fichero y, si eso no decide, la que siguen más catálogos. La otra no se sube ni sale en `payloads.json`. Si el duplicado solo se ve al descargar (una fuente nueva o una versión nueva), se sube una vez y `prune` lo borra pasadas 24 h. El log lo apunta. Si el duplicado no va a cambiar, ponlo en `overrides.toml` con `skip = true`.

## Validación antes de publicar

Si `sync` regeneró `payloads.json`, antes del commit `python scripts/mirror.py validate` lo comprueba contra [`payloads.schema.json`](../payloads.schema.json) y mira que cada `icon_key` exista en `icons.json`. Si algo falla no hay commit y `main` se queda con el catálogo anterior (los binarios ya subidos sí se quedan en la Release). Si menos del 95 % de los payloads tiene icono, solo avisa.

## Iconos

Si no tiene un logo válido, el payload lleva el icono de su categoría. En `overrides.toml`, `icon = "<url>"` pone otro e `icon = false` lo quita.

## Desarrollo

`pip install -e '.[dev]'` y `pre-commit install`. Los términos están en [`CONTEXT.md`](../CONTEXT.md).
