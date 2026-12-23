# Cómo contribuir

*This guide is in Spanish, like the code comments and commits. Issues and pull requests in English are welcome.*

## Avisar de un problema o pedir un payload

Abre una [issue](https://github.com/dsancalm/ps5-payloads-mirror/issues).

- Si algo no funciona, di qué payload es, su versión, tu firmware y tu versión de Payload Manager.
- Si el payload se descarga bien pero falla en la consola, avisa a su autor: el enlace «Fuente» de la tabla del [README](README.es.md#payloads) lleva a su repo. Aquí solo se copia el binario.
- Si es un fallo de seguridad, no abras una issue: mira [SECURITY.md](SECURITY.md).

## Añadir o corregir un payload

Solo se tocan a mano los ficheros de `sources/manual/`. Lo demás de `sources/`, menos `upstreams.toml`, lo genera el mirror.

1. Para añadir uno que no está en los repos de origen, pon la URL de su repo en [`additional.json`](sources/manual/additional.json).
2. Para cambiar su nombre, descripción, categoría, icono o fichero, o para excluirlo, usa [`overrides.toml`](sources/manual/overrides.toml). Los campos están explicados al principio del fichero.

El repo del payload tiene que publicar un `.elf` o un `.bin` en sus releases de GitHub o Gitea, suelto o dentro de un ZIP. Al fusionar el cambio, el mirror se ejecuta solo y lo publica.

## Preparar el entorno

Necesitas Python 3.11 o superior y `git`.

```bash
pip install -e '.[dev]'
pre-commit install
```

## Probar los cambios

Lo mismo que comprueba el CI en cada pull request:

```bash
ruff check scripts tests
ruff format --check scripts tests
python -m unittest discover -s tests
```

Para ejecutar los pasos del mirror sin publicar nada:

```bash
python scripts/mirror.py discover        # une los catálogos de origen
python scripts/mirror.py icons           # copia y busca los iconos
python scripts/mirror.py sync            # simulación: qué se actualizaría
```

`sync` hace muchas peticiones a la API de GitHub. Pon un token en `GITHUB_TOKEN` para no llegar al límite. `discover` e `icons` cambian ficheros generados: no los subas en el pull request.

Los términos del código están en [CONTEXT.md](CONTEXT.md), y cómo se comporta el mirror cuando algo falla, en [docs/operacion.md](docs/operacion.md).

## Estilo

- Código e identificadores en inglés; comentarios, commits y documentación en castellano. El formato lo pone `ruff`.
- El README está en inglés y en castellano: cambia siempre los dos.
- No edites a mano lo que hay entre marcas `<!-- ..._START -->` y `<!-- ..._END -->`: se regenera en cada ejecución.

## Pull requests

1. Crea una rama desde `main`.
2. Abre el pull request contra `dsancalm/ps5-payloads-mirror`. Este repo es un fork, así que GitHub propone por defecto el de itsPLK.
3. Pon el título como `tipo: resumen`, con `feat`, `fix`, `docs`, `refactor`, `test`, `ci` o `chore`. De ahí sale la versión, como se explica en [Releases del código](docs/operacion.md#releases-del-código).

## Condiciones

Lo que aportes se publica con la licencia [MIT](LICENSE) del repo. Firma cada commit con `git commit -s`: añade una línea `Signed-off-by` con la que aceptas el [Developer Certificate of Origin 1.1](https://developercertificate.org/), es decir, que puedes aportar ese código. Si copias código de otro proyecto, dilo en el pull request y añade su aviso a [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
