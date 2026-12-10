# PS5 Payloads Mirror

Mirror unificado de payloads para PS5. Reúne en un solo catálogo los payloads de tres mirrors de la comunidad, comprueba cada hora si sus autores han publicado versiones nuevas y guarda una copia verificada de cada binario en la [Release `payloads-mirror`](../../releases/tag/payloads-mirror).

Repos de origen que se vigilan:

- [itsPLK/ps5-payloads-mirror](https://github.com/itsPLK/ps5-payloads-mirror) (el original)
- [yanlong1989/ps5-payloads-mirror](https://github.com/yanlong1989/ps5-payloads-mirror)
- [lucaszhongsj/ps5-payloads-atlas](https://github.com/lucaszhongsj/ps5-payloads-atlas)

Si cualquiera de ellos añade un payload que aquí no está, se incorpora en la siguiente ejecución y se abre una issue para revisarlo.

## Usarlo en Payload Manager

En el panel de [Payload Manager](https://github.com/itsPLK/ps5-payload-manager) ve a **Settings → Manage Sources → Add Source** y pega:

```
https://raw.githubusercontent.com/dsancalm/ps5-payloads-mirror/main/payloads.json
```

Cada entrada lleva su SHA-256, así que Payload Manager rechaza cualquier descarga alterada.

## Payloads

<!-- STATS_START -->
**0 payloads publicados** de 101 fuentes activas (6 excluidas). Categorías: .
<!-- STATS_END -->

<!-- PAYLOADS_START -->
| Payload | Versión | Descripción | Actualizado | Visto en | Fuente | Descarga |
| --- | --- | --- | --- | --- | --- | --- |
<!-- PAYLOADS_END -->

## Cómo funciona

Un workflow de GitHub Actions ([`hourly.yml`](.github/workflows/hourly.yml)) se ejecuta cada hora, en el minuto 23:

1. **discover** lee los catálogos de los repos de origen ([`sources/upstreams.toml`](sources/upstreams.toml)), los une por repositorio (`host/owner/repo`) y aplica las correcciones de [`sources/manual/overrides.toml`](sources/manual/overrides.toml). Si un catálogo de origen falla o pierde más del 30 % de sus entradas, se usa su última copia buena.
2. **sync** consulta la última release estable de cada autor, elige el fichero del payload, lo descarga, comprueba su SHA-256 con el que publica GitHub, lo sube a la Release y vuelve a comprobarlo. Solo entonces actualiza la entrada en `payloads.json`.
3. **render** regenera la tabla de este README; después se hace el commit.
4. **prune** borra de la Release los ficheros que el catálogo ya no usa, cuando el commit ya está publicado, y guarda sus descargas en `download_stats.json`.

Ficheros generados: `payloads.json` (catálogo para Payload Manager), `SHA256SUMS`, `mirror-health.json`, `sources/catalog.json` (todas las fuentes, también las excluidas) y `sources/state.json`.

Para probarlo en local (Python 3.11 o superior, sin dependencias):

```bash
python scripts/mirror.py discover        # une los catálogos de origen
python scripts/mirror.py sync            # simulación: qué se actualizaría
python -m unittest discover -s tests     # tests
```

## Qué se publica

Solo payloads `.elf` o `.bin` de código abierto con releases en GitHub o Gitea. No se publican herramientas orientadas a la piratería (descargar o instalar paquetes desde internet; convertir, reempaquetar o editar volcados de juegos) ni las que manipulan cuentas de PSN. Las exclusiones y su motivo están en [`sources/manual/overrides.toml`](sources/manual/overrides.toml).

Cada payload pertenece a su autor y conserva su propia licencia; el enlace «Fuente» de cada fila lleva a su código y a la release original. Instalar contenido de terceros es responsabilidad de quien lo instala.

## Créditos y licencia

El código de este repositorio es propio y se publica con licencia [MIT](LICENSE). La idea de un catálogo agregado con correcciones manuales y la protección contra catálogos que encogen vienen de [ps5-payloads-atlas](https://github.com/lucaszhongsj/ps5-payloads-atlas) (MIT); la publicación verificada en dos fases, de [yanlong1989/ps5-payloads-mirror](https://github.com/yanlong1989/ps5-payloads-mirror); y el formato del catálogo y los iconos, del mirror original de [itsPLK](https://github.com/itsPLK/ps5-payloads-mirror).
