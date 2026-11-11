#!/bin/bash
# Servicio db-backup: backup COMPLETO inicial y luego INCREMENTALES periodicos.
set -uo pipefail
INTERVALO="${BACKUP_INTERVALO_SEG:-600}"

echo "[db-backup] Esperando a PostgreSQL en ${PGHOST:-db}..."
until pg_isready -h "${PGHOST:-db}" -q; do sleep 2; done

if [[ ! -s "${BACKUP_DIR:-/backups/pg}/CADENA_ACTUAL" ]]; then
  bash /scripts/backup.sh full || echo "[db-backup] ERROR en el backup completo inicial"
fi

echo "[db-backup] Incrementales cada ${INTERVALO}s (manual: docker compose exec db-backup bash /scripts/backup.sh incr)"
while true; do
  sleep "$INTERVALO"
  bash /scripts/backup.sh incr || echo "[db-backup] ERROR en backup incremental"
done
