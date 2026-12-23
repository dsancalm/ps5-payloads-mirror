# Operación del mirror

Qué hace el mirror cuando algo falla y cómo se publica. El flujo normal está en el [README](../README.es.md#cómo-funciona), los términos en [CONTEXT.md](../CONTEXT.md) y cómo preparar el entorno en [CONTRIBUTING.md](../CONTRIBUTING.md).

## Payloads que fallan

Cada 6 horas el mirror mira la última release de cada fuente activa. Los fallos seguidos se apuntan por `id` en `sources/failure-state.json`:

- Con 3 fallos seguidos, `sync` abre una issue en este repo con el último error. Solo se abre una por racha. Si GitHub no deja crearla, se vuelve a intentar en la siguiente ejecución.
- El mirror no excluye ni borra nada por su cuenta. Mientras falla, el payload sigue publicado con su última copia buena. Para eso está el mirror, sobre todo cuando el autor borra su repo.
- En cuanto vuelve a funcionar (o no hay nada nuevo que bajar), el contador vuelve a cero. Si falla otras tres veces seguidas, se abre otra issue.
- Los errores pasajeros no cuentan ni ponen el contador a cero: límite de peticiones (429 o 403 de cuota), cortes de red, timeouts y HTTP 408, 500, 502, 503 y 504.
- En `mirror-health.json`, `sources_failing_repeatedly` dice cuántas fuentes llevan 3 fallos o más.

Si una fuente ha desaparecido para siempre o ya no interesa, exclúyela a mano en `sources/manual/overrides.toml` con `skip = true` y un `reason`. Así deja de publicarse, y 24 h después `prune` borra su binario de la Release.

Los avisos solo llegan como issues de GitHub, no hay webhook. Por eso el workflow necesita `issues: write`.

## Binarios duplicados

Si dos fuentes activas dan el mismo binario (mismo SHA-256), se publica solo una. Suele ser un repo renombrado que un origen sigue listando con el nombre viejo. Se queda la del repo que aloja de verdad el fichero y, si eso no decide, la que siguen más catálogos. La otra no se sube ni sale en `payloads.json`. Si el duplicado solo se ve al descargar (una fuente nueva o una versión nueva), se sube una vez y `prune` lo borra pasadas 24 h. El log lo apunta. Si el duplicado no va a cambiar, ponlo en `overrides.toml` con `skip = true`.

## Licencias

En cada ejecución, `licenses` pregunta a la API de GitHub o de Gitea la licencia del repo de cada payload publicado y la guarda en `sources/licenses.json`. La lista sale en [`THIRD-PARTY-NOTICES.md`](../THIRD-PARTY-NOTICES.md).

- Si un repo no tiene licencia o no se reconoce, abre una issue, una vez por repo. El payload sigue publicado.
- Si el autor la pone en otro sitio, apúntala en `overrides.toml` con `license = "MIT"` (el identificador SPDX que toque). Hace falta con Codeberg, porque su API no la da.
- Si un repo desaparece o no responde, se queda la última licencia que se vio.

## Iconos

Si no tiene un logo válido, el payload lleva el icono de su categoría. En `overrides.toml`, `icon = "<url>"` pone otro e `icon = false` lo quita.

## Validación antes de publicar

Si `sync` regeneró `payloads.json`, antes del commit `python scripts/mirror.py validate` lo comprueba contra [`payloads.schema.json`](../payloads.schema.json) y mira que cada `icon_key` exista en `icons.json`. Si algo falla no hay commit y `main` se queda con el catálogo anterior (los binarios ya subidos sí se quedan en la Release). Si menos del 95 % de los payloads tiene icono, solo avisa.

## Releases del código

Los payloads se publican solos en la Release `payloads-mirror`. Las versiones `v1.2.3` son del código y van aparte, en [`release.yml`](../.github/workflows/release.yml):

- Con cada cambio en `main`, si pasan los tests y toca versión nueva, publica una pre-release con el tag, las notas y el código en un `.tar.gz`. Las notas dicen qué cambia desde la versión anterior, sea pre-release o final. Si hay un borrador `v…` hecho a mano, se para con un error para no publicarlo por equivocación.
- La versión sale de los títulos de los PR desde la última: `feat:` sube la segunda cifra, `fix:` la tercera y un `!` (`feat!:`) la primera. Con otros tipos no hay release nueva. Lo que solo toca `sources/` no cuenta.
- Para pasar una a final, edítala en [Releases](../../../releases), desmarca la opción de pre-release y guarda.
- «Latest» se queda en `payloads-mirror`, para que `/releases/latest` siga llevando a los payloads. GitHub se lo pone a la versión al pasarla a final y el workflow se lo devuelve enseguida.
