# Disparador externo del mirror horario

GitHub no garantiza los workflows con `schedule`: los retrasa en horas de carga y a veces los descarta sin dejar rastro. En este repo, del 10 al 12 de diciembre de 2026 solo llegaron 3 de unas 50 ejecuciones horarias. Por eso el mirror se lanza cada hora desde un servicio externo que llama a la API `workflow_dispatch`, y el cron de [`hourly.yml`](../.github/workflows/hourly.yml) queda de respaldo (el job `gate` lo descarta si ya hubo una ejecución en los últimos 45 minutos).

## 1. Token de GitHub

En GitHub, *Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token*:

- **Repository access:** *Only select repositories* → `dsancalm/ps5-payloads-mirror`.
- **Permissions → Repository permissions → Actions:** *Read and write* (no hace falta nada más).
- **Expiration:** la que prefieras; apunta la fecha para renovarlo antes de que caduque.

El token solo puede lanzar o cancelar workflows de este repo; no puede tocar el código ni la Release.

## 2. Tarea en cron-job.org

Crea una cuenta gratuita en [cron-job.org](https://cron-job.org) y una tarea nueva (*Create cronjob*):

- **URL:** `https://api.github.com/repos/dsancalm/ps5-payloads-mirror/actions/workflows/hourly.yml/dispatches`
- **Execution schedule:** cada hora, en el minuto 17 (o el que quieras, mejor lejos del 0).
- En la pestaña **Advanced**:
  - **Request method:** `POST`
  - **Headers:**
    - `Authorization`: `Bearer <token del paso 1>`
    - `Accept`: `application/vnd.github+json`
    - `X-GitHub-Api-Version`: `2022-11-28`
    - `Content-Type`: `application/json`
  - **Request body:** `{"ref":"main"}`
- En **Notifications**, activa el aviso por correo cuando la tarea falle (por ejemplo, si el token caduca).

Pulsa *Test run*: debe responder `200` (o `204`) y en la pestaña *Actions* del repo aparecerá una ejecución `workflow_dispatch` de «Mirror horario».

## Comprobar que funciona

```bash
gh run list --workflow hourly.yml --limit 24
```

Debería verse una ejecución `workflow_dispatch` por hora. Las de tipo `schedule` que lleguen después terminan en unos segundos con el aviso «el cron de respaldo no hace nada».
