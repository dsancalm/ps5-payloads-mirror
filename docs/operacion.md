# Fallos, avisos e iconos

## Payloads que fallan

Cada 6 horas el mirror consulta la última release de cada fuente activa. Los fallos consecutivos se registran por `id` en `sources/failure-state.json`, con los siguientes criterios:

- Con 3 fallos consecutivos, `sync` abre una issue en este repo con el último error. Solo se abre una por racha. Si GitHub no permite crearla, se vuelve a intentar en la siguiente ejecución.
- El mirror no excluye ni borra nada por su cuenta. Mientras falla, el payload sigue publicado con su última copia válida. Esa es la función del mirror, sobre todo cuando el autor borra su repo.
- Cuando la fuente vuelve a funcionar (o no hay nada nuevo que descargar), el contador vuelve a cero. Si falla otras tres veces consecutivas, se abre otra issue.
- Los errores transitorios no se cuentan ni ponen el contador a cero: límite de peticiones (429 o 403 de cuota), cortes de red, timeouts y HTTP 408, 500, 502, 503 y 504.
- En `mirror-health.json`, `sources_failing_repeatedly` indica cuántas fuentes acumulan 3 fallos o más.

Si una fuente ha desaparecido definitivamente o ya no interesa, se excluye a mano en `sources/manual/overrides.toml` con `skip = true` y un `reason`. A partir de ese momento deja de publicarse y, 24 h después, `prune` borra su binario de la Release.

Los avisos se envían únicamente como issues de GitHub, sin webhook. Por este motivo el workflow necesita el permiso `issues: write`.

## Binarios duplicados

Si dos fuentes activas ofrecen el mismo binario (mismo SHA-256), solo se publica una. Suele tratarse de un repo renombrado que un origen sigue listando con el nombre antiguo. Se conserva la fuente del repo que aloja realmente el fichero y, si este criterio no decide, la que siguen más catálogos. La otra no se sube ni aparece en `payloads.json`.

Si el duplicado solo se detecta al descargarlo (una fuente nueva o una versión nueva), se sube una vez y `prune` lo borra pasadas 24 h. El log lo registra. Si el duplicado no va a cambiar, se debe excluir en `overrides.toml` con `skip = true`.

## Licencias

En cada ejecución, `licenses` consulta en la API de GitHub o de Gitea la licencia del repo de cada payload publicado y la guarda en `sources/licenses.json`. La lista se publica en [`THIRD-PARTY-NOTICES.md`](../THIRD-PARTY-NOTICES.md).

- Si un repo no tiene licencia o no se reconoce, se abre una issue, una vez por repo. El payload sigue publicado.
- Si el autor la indica en otro sitio, se anota en `overrides.toml` con `license = "MIT"` (el identificador SPDX que corresponda). Es necesario con Codeberg, porque su API no la proporciona.
- Si un repo desaparece o no responde, se mantiene la última licencia conocida.

## Validación antes de publicar

Si `sync` ha regenerado `payloads.json`, antes del commit se ejecuta `python scripts/mirror.py validate`, que lo comprueba contra [`payloads.schema.json`](../payloads.schema.json) y verifica que cada `icon_key` exista en `icons.json`. Si algo falla, no se realiza el commit y `main` conserva el catálogo anterior (los binarios ya subidos sí permanecen en la Release). Si menos del 95 % de los payloads tiene icono, solo se muestra un aviso.

## Iconos

Los payloads que no tienen un logo válido llevan el icono de su categoría. En `overrides.toml`, `icon = "<url>"` establece otro icono e `icon = false` lo quita.

## Desarrollo

Para preparar el entorno de desarrollo se ejecutan los comandos `pip install -e '.[dev]'` y `pre-commit install`. Los términos utilizados en el código se definen en [`CONTEXT.md`](../CONTEXT.md).

## Releases del código

Los payloads se publican automáticamente en la Release `payloads-mirror`. Las versiones `v1.2.3` corresponden al código y se publican aparte, mediante [`release.yml`](../.github/workflows/release.yml):

- Con cada cambio en `main`, si pasan los tests y corresponde una versión nueva, se publica una pre-release con el tag, las notas y el código en un `.tar.gz`. Las notas indican los cambios desde la versión anterior, sea pre-release o final. Si existe un borrador `v…` creado a mano, el workflow se detiene con un error para no publicarlo por equivocación.
- La versión se calcula a partir de los títulos de los PR desde la última: `feat:` incrementa la segunda cifra, `fix:` la tercera y un `!` (`feat!:`) la primera. Con otros tipos no hay release nueva. Los cambios que solo afectan a `sources/` no cuentan.
- Para convertir una pre-release en final, se edita en [Releases](../../../releases), se desmarca la opción de pre-release y se guarda.
- «Latest» se mantiene en `payloads-mirror`, para que `/releases/latest` siga llevando a los payloads. GitHub se lo asigna a la versión al pasarla a final y el workflow lo devuelve enseguida.
