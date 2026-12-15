# Disparador externo del mirror horario (Cloudflare Worker)

GitHub no garantiza los workflows con `schedule`: los retrasa en horas de carga y a veces los descarta sin dejar rastro. En este repo, del 10 al 14 de diciembre de 2026 solo llegaron 6 de unas 100 ejecuciones horarias. Por eso el mirror se lanza cada hora desde un Cloudflare Worker con un Cron Trigger que llama a la API `workflow_dispatch`, y el cron de [`hourly.yml`](../.github/workflows/hourly.yml) queda de respaldo (el job `gate` lo descarta si ya hubo una ejecución en los últimos 45 minutos).

Todo cabe en el plan gratuito de Cloudflare: permite 5 Cron Triggers por cuenta y este Worker usa uno, con 24 ejecuciones al día.

## 1. Token de GitHub

En GitHub, *Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token*:

- **Repository access:** *Only select repositories* → `dsancalm/ps5-payloads-mirror`.
- **Permissions → Repository permissions → Actions:** *Read and write* (no hace falta nada más).
- **Expiration:** la que prefieras; apunta la fecha para renovarlo antes de que caduque.

El token solo puede gestionar los workflows de este repo (lanzarlos, cancelarlos, volver a ejecutarlos…); no puede tocar el código ni la Release. Copia el valor al crearlo, porque GitHub no lo vuelve a mostrar.

## 2. Crear el Worker

1. Crea una cuenta gratuita en [Cloudflare](https://dash.cloudflare.com/sign-up) si no la tienes.
2. En el panel, ve a [**Workers & Pages**](https://dash.cloudflare.com/?to=/:account/workers-and-pages) → **Create application** → **Start with Hello World!** → **Get started** (según la versión del panel, el botón puede llamarse **Create Worker**).
3. Ponle de nombre `ps5-mirror-cron` y pulsa **Deploy**.
4. Pulsa **Edit code**, borra el ejemplo `Hello World` y pega el contenido de [`worker/index.js`](../worker/index.js), que es el código versionado en este repositorio; después pulsa **Deploy**. No añadas el token al código.

El Worker no tiene manejador `fetch`, así que nadie puede lanzarlo visitando su dirección web: solo se ejecuta con el Cron Trigger. La configuración reproducible de Wrangler, incluido el horario, está en [`worker/wrangler.toml`](../worker/wrangler.toml).

## 3. Guardar el token como secreto

En el Worker, ve a **Settings** → **Variables and Secrets** → **Add**:

- **Type:** `Secret`
- **Variable name:** `GITHUB_TOKEN`
- **Value:** el token del paso 1

Pulsa **Deploy**. El valor queda oculto en el panel y no aparece en el código.

## 4. Programarlo cada hora

En el Worker, ve a **Settings** → **Triggers** → **Cron Triggers** → **Add**, elige el modo de expresión **Cron** (no el horario guiado) y escribe:

```
17 * * * *
```

Es decir, cada hora en el minuto 17 (los Cron Triggers de Cloudflare van en hora UTC; da igual para una tarea horaria). Mejor lejos del minuto 0, que es cuando más se acumulan las colas de GitHub, y antes del minuto 23, el del cron de respaldo, para que este se descarte cuando llegue. Guarda el cambio; puede tardar hasta 15 minutos en activarse.

Opcional: en **Settings** → **Domains & Routes** puedes desactivar la dirección `workers.dev`, porque este Worker no la necesita.

## Comprobar que funciona

Pasado el primer minuto 17 tras activarlo:

- En el Worker, **Settings** → **Trigger Events** → **View events**: cada ejecución aparece con su resultado (guarda las 100 últimas). Si sale un error con `401`, el token está mal copiado o ha caducado; si sale `403` o `404`, al token le falta el permiso *Actions: Read and write* o no incluye este repo; si sale `422`, la rama `main` o el workflow han cambiado de nombre.
- En GitHub, pestaña *Actions* del repo, o con:

  ```bash
  gh run list --workflow hourly.yml --limit 24
  ```

  Debería verse una ejecución `workflow_dispatch` por hora. Las de tipo `schedule` que lleguen después terminan en unos segundos con el aviso «el cron de respaldo no hace nada».

## Cuando caduque el token

Crea uno nuevo como en el paso 1 y sustitúyelo en **Settings** → **Variables and Secrets** → `GITHUB_TOKEN` (editar → pegar → **Deploy**; si el panel no deja editarlo, bórralo y vuelve a añadirlo con el mismo nombre). No hay que tocar el código ni el Cron Trigger. Mientras tanto, el cron de respaldo de GitHub sigue lanzando el mirror cuando llega.
