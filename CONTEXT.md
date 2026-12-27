# Glosario del mirror

- **Origen** (upstream): un catálogo ajeno que se vigila, declarado en `sources/upstreams.toml`. Su `label` es lo que aparece en `seen_in`.
- **Fuente** (slot): una entrada de `sources/catalog.json`. Su identidad es la clave `host/owner/repo` en minúsculas. Un alta manual puede añadir `#variante` para publicar otro payload del mismo repo.
- **id**: el identificador que usa Payload Manager para favoritos y autoload. Una vez publicado no cambia nunca.
- **Corrección** (override): una tabla de `sources/manual/overrides.toml` para una clave. Cambia campos de la fuente, o la excluye con `skip = true`; un `skip` de un repo que ningún origen lista lo registra como excluido sin origen. Su `id` solo se aplica a fuentes nuevas. Al quitarla, la fuente recupera los valores de los orígenes (en una huérfana, los que guardó `overridden`).
- **Alta manual**: un repo de `sources/manual/additional.json`. Entra como si lo listara un origen llamado `manual`.
- **Huérfana**: una fuente que ya no lista ningún origen (`seen_in: []`). Se conserva con su copia, salvo que solo la listara un origen ya quitado, o que estuviera excluida y ya no tenga `skip`.
- **Copia** (record): lo que hay publicado en la Release para una fuente: fichero, versión y SHA-256. Se guarda en `sources/state.json` por id.
- **Release del mirror**: la Release `payloads-mirror` de este repo, donde se suben los binarios.
- **Release del código**: una Release con versión (`v1.2.3`) de los scripts y los workflows. No lleva payloads.
- **Conjunto publicado**: las fuentes que aparecen en `payloads.json`, es decir, las activas con copia y sin duplicar a otra.
- **Duplicado**: una fuente activa cuyo binario es idéntico al de otra. Se publica solo una de las dos.
- **Retirado**: un fichero de la Release que el catálogo publicado ya no usa (`sources/retired.json`). `prune` lo borra pasadas 24 h.
- **Almacén de iconos**: `icons.json`, de clave a data URI. Tras cada publicación solo guarda los iconos publicados.
- **Origen de un icono**: de dónde sale el icono, guardado en `sources/icon-state.json`. Puede ser `upstream` (el original), `auto` (encontrado en el repo), `manual` (la corrección `icon`) o `fallback` (el dibujo de su categoría).
- **Licencia**: el identificador SPDX de la licencia del repo de una fuente publicada, guardado en `sources/licenses.json`. `NONE` indica que el repo no tiene licencia y `NOASSERTION` que no se sabe cuál es. Es un dato informativo y no influye en qué se publica.
- **Snapshot**: la última copia buena de un origen (`sources/snapshots/`). Se usa si el origen falla o pierde más del 30 % de sus entradas (si tenía al menos 10).
