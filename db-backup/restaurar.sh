#!/bin/bash
# =============================================================================
#  Restauracion de PostgreSQL desde la cadena de backups (completo + incrementales)
#  usando pg_combinebackup (PG17).
#
#  Modo 1 (prueba de restauracion, servicio db-restore):
#     reconstruye en el volumen pg_restore_data y ARRANCA una BD nueva.
#  Modo 2 (recuperacion ante desastre, SOLO_RESTAURAR=1):
#     reconstruye sobre el volumen indicado y termina (ver scripts/demo/06-desastre-db.sh).
#
#  Variables opcionales:
#    RESTAURAR_CADENA=cadena-...   (por defecto la cadena actual)
#    RESTAURAR_HASTA=01            (restaurar solo hasta el backup NN, inclusive)
# =============================================================================
set -euo pipefail
BACKUP_DIR="${BACKUP_DIR:-/backups/pg}"
PGDATA="${PGDATA:-/var/lib/postgresql/data}"
CADENA="${RESTAURAR_CADENA:-$(cat "$BACKUP_DIR/CADENA_ACTUAL")}"

mapfile -t TODOS < <(ls -d "$BACKUP_DIR/$CADENA"/[0-9][0-9]-* | grep -v '\.tmp$' | sort)
DIRS=()
for d in "${TODOS[@]}"; do
  n="$(basename "$d" | cut -c1-2)"
  if [[ -z "${RESTAURAR_HASTA:-}" ]] || (( 10#$n <= 10#$RESTAURAR_HASTA )); then DIRS+=("$d"); fi
done
[[ ${#DIRS[@]} -gt 0 ]] || { echo "[restore] No hay backups para restaurar"; exit 1; }

echo "[restore] Cadena: $CADENA"
printf '[restore]   usando %s\n' "${DIRS[@]}"

STAGE=/tmp/restaurado
rm -rf "$STAGE"
if [[ ${#DIRS[@]} -eq 1 ]]; then
  echo "[restore] Solo hay backup completo: copiando..."
  cp -a "${DIRS[0]}" "$STAGE"
else
  echo "[restore] pg_combinebackup: completo + $(( ${#DIRS[@]} - 1 )) incremental(es)"
  pg_combinebackup "${DIRS[@]}" -o "$STAGE"
fi

mkdir -p "$PGDATA"
find "$PGDATA" -mindepth 1 -delete
cp -a "$STAGE"/. "$PGDATA"/
rm -rf "$STAGE" "$PGDATA/postmaster.pid"
chown -R postgres:postgres "$PGDATA"
chmod 700 "$PGDATA"
echo "[restore] Datos restaurados en $PGDATA (hasta $(basename "${DIRS[-1]}"))"

if [[ "${SOLO_RESTAURAR:-0}" == "1" ]]; then
  exit 0
fi
echo "[restore] Arrancando PostgreSQL restaurado..."
exec docker-entrypoint.sh postgres
