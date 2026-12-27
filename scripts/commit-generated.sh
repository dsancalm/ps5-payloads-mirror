#!/usr/bin/env bash
# Adaptado del paso de commit de lucaszhongsj/ps5-payloads-atlas
# (https://github.com/lucaszhongsj/ps5-payloads-atlas), MIT License,
# Copyright (c) 2026 lucaszhongsj. Ver el aviso completo en THIRD-PARTY-NOTICES.md.
# Publica en main los ficheros generados. Si main avanzó mientras tanto (por
# ejemplo, una edición manual de sources/manual/), rehace el commit encima del
# main nuevo copiando los ficheros generados: son instantáneas, no diffs.
set -euo pipefail
message="$1"
# La lista de ficheros generados vive en Paths.generated() (scripts/mirror/paths.py).
mapfile -t files < <(python scripts/mirror.py generated-files)
if [ "${#files[@]}" -eq 0 ]; then
  echo "::error::mirror.py generated-files no devolvió nada"
  exit 1
fi

git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"

stage() {
  for f in "${files[@]}"; do
    if [ -e "$f" ]; then git add -A -- "$f"; fi
  done
}

stage
if git diff --cached --quiet; then
  echo "Sin cambios que publicar"
  exit 0
fi

saved="${RUNNER_TEMP:-/tmp}/generated-$$"
rm -rf "$saved" && mkdir -p "$saved"
for f in "${files[@]}"; do
  if [ -e "$f" ]; then mkdir -p "$saved/$(dirname "$f")" && cp -a "$f" "$saved/$f"; fi
done

for attempt in 1 2 3; do
  git fetch --no-tags origin main
  git reset --hard FETCH_HEAD
  cp -a "$saved/." .
  # Los README y los avisos tienen prosa escrita a mano: se parte de la de main y solo se rehace la tabla.
  git checkout FETCH_HEAD -- README.md README.en.md THIRD-PARTY-NOTICES.md && python scripts/mirror.py render >/dev/null
  stage
  if git diff --cached --quiet; then
    echo "Sin cambios respecto al main actual"
    exit 0
  fi
  # Un push con clave de despliegue sí lanza los workflows (con GITHUB_TOKEN, no): [skip ci] evita una release y unos tests cada 6 horas.
  git commit -m "$message" -m "[skip ci]"
  if git push origin HEAD:main; then
    echo "Publicado $(git rev-parse --short HEAD)"
    exit 0
  fi
  echo "::warning::main se movió; reintento $attempt/3"
  sleep $((attempt * 3))
done
echo "::error::No se pudo hacer push tras 3 intentos"
exit 1
