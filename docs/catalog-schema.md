# Esquema de `payloads.json`

El catálogo público usa un envoltorio JSON con `name`, `icons_url` y `payloads`. Esta versión añade `version: 1` y `schema`, que enlaza al [JSON Schema versionado](../payloads.schema.json). La versión es la del contrato del catálogo, no la de la aplicación ni la de cada payload.

## Compatibilidad con Payload Manager

Antes de añadir esos campos se comprobó el parser del proyecto [`itsPLK/ps5-payload-manager`](https://github.com/itsPLK/ps5-payload-manager): `src/repository.c` extrae las propiedades conocidas del objeto raíz (`name`, `payloads` y `icons_url`) y no rechaza propiedades adicionales. Para cada payload también extrae campos por nombre y omite los que no conoce. Por eso `version` y `schema` son compatibles con el parser actual; no se cambia la forma de `payloads` ni los campos que consume.

Si en el futuro cambia el formato de manera incompatible, debe subirse `version`, actualizar `payloads.schema.json` y volver a verificar el parser antes de publicar.

## Validación local

```bash
pip install -r requirements.txt
python scripts/mirror.py validate
```

El workflow del mirror ejecuta este paso antes de cada commit: si `payloads.json` no cumple el esquema, esa ejecución no publica nada.

El esquema permite propiedades adicionales intencionadamente, para que los campos nuevos no rompan clientes que solo consumen los que conocen.
