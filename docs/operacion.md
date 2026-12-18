# Fallos, avisos e iconos

## Payloads que fallan

El mirror revisa cada 6 horas la última release de cada fuente activa. Los fallos seguidos se guardan por `id` en `sources/failure-state.json`:

- A los **3 fallos seguidos**, `sync` abre una issue en este repositorio con el último error. Solo se abre una por racha; si GitHub no deja crearla, se reintenta en la siguiente ejecución.
- **Nunca se excluye ni se borra nada automáticamente.** Mientras falla, el payload sigue publicado con su última copia buena; esa es la razón de ser del mirror, sobre todo cuando el autor borra su repo.
- En cuanto vuelve a funcionar (o no hay nada nuevo que bajar), su contador se pone a cero. Si vuelve a fallar tres veces seguidas, se abre otra issue.
- Los errores pasajeros —límite de peticiones (429 o 403 de cuota), cortes de red, timeouts y HTTP 5xx— no cuentan ni ponen el contador a cero.
- `mirror-health.json` indica en `sources_failing_repeatedly` cuántas fuentes llevan 3 fallos o más.

Si una fuente ha desaparecido para siempre o ya no interesa, exclúyela a mano en `sources/manual/overrides.toml` con `skip = true` y un `reason`. Al excluirla deja de publicarse y, 24 h después, `prune` borra su binario de la Release.

Las alertas se envían **solo como GitHub Issues**; no se usa webhook. El workflow necesita `issues: write`.

## Binarios duplicados

Si dos fuentes activas dan exactamente el mismo binario (mismo SHA-256; suele ser un repo renombrado que un catálogo de origen sigue listando con el nombre viejo), se publica solo una: la del repo que aloja de verdad el fichero o, si no, la que siguen más catálogos. Lo decide `scripts/mirror/published.py`: `sync` lo consulta para no volver a subir la copia repetida y `build_outputs` para dejarla fuera de `payloads.json`; después `prune` borra de la Release lo que `payloads.json` ya no lista. Solo la primera vez (las dos fuentes son nuevas o reciben a la vez una versión nueva) se sube la copia repetida, que se borra pasadas 24 h. El log de cada ejecución lo anota; si el duplicado no va a cambiar, conviene añadirlo a `overrides.toml` con `skip = true`.

## Validación antes de publicar

Antes de cada commit, `python scripts/mirror.py validate` comprueba `payloads.json` contra [`payloads.schema.json`](../payloads.schema.json) y que todo `icon_key` exista en `icons.json`. Si algo falla, esa ejecución no publica nada y el catálogo anterior sigue en `main`. Si menos del 95 % de los payloads tiene icono, solo avisa.

## Iconos

Si no se encuentra un logo válido en el catálogo o repositorio de origen, el mirror asigna un icono vectorial neutral de su categoría. No se presenta como el logo oficial del payload; una corrección `icon` en `overrides.toml` lo reemplaza y `icon = false` permite desactivarlo.

## Desarrollo

Instala el proyecto y sus herramientas con `pip install -e '.[dev]'` y los hooks con `pre-commit install`. Antes de subir cambios ejecuta `ruff check scripts tests`, `ruff format --check scripts tests` y `python -m unittest discover -s tests -v`; el CI hace lo mismo.

El código está en `scripts/mirror/`, un módulo por paso (`discover`, `icons`, `sync`, `outputs`) más `slots` (reglas de cada fuente del catálogo), `published` (qué se publica), `github` (la Release del mirror y las issues) y `http`. Los términos están en [`CONTEXT.md`](../CONTEXT.md).
