#!/bin/bash
# =============================================================================
#  Backup fisico de PostgreSQL 17: COMPLETO inicial + INCREMENTALES.
#
#  Uso:  bash /scripts/backup.sh full   -> inicia una nueva cadena (backup completo)
#        bash /scripts/backup.sh incr   -> incremental sobre el ultimo backup de la cadena
#
#  Los incrementales usan la funcion nativa de PG17 (pg_basebackup --incremental):
#  solo copian los bloques que cambiaron desde el backup anterior (gracias a
#  summarize_wal=on en el servidor). Se guardan en el volumen pg_backups, que
#  NO es el volumen de datos de la BD en operacion y solo lo monta este servicio.
#
#  Estructura:
#    /backups/pg/CADENA_ACTUAL
#    /backups/pg/cadena-<ts>/00-full-<ts>/
#    /backups/pg/cadena-<ts>/01-incr-<ts>/
#    /backups/pg/cadena-<ts>/02-incr-<ts>/ ...
#    /backups/pg/historial.log
# =============================================================================
set -euo pipefail

TIPO="${1:-incr}"
BACKUP_DIR="${BACKUP_DIR:-/backups/pg}"
mkdir -p "$BACKUP_DIR"

# Credenciales desde Docker secret -> archivo .pgpass temporal (no queda en la imagen)
export PGPASSFILE=/tmp/.pgpass
printf '%s:5432:*:%s:%s\n' "${PGHOST:-db}" "${PGUSER:-replicador}" "$(tr -d '\r\n' < "$PG_PASSWORD_FILE")" > "$PGPASSFILE"
chmod 600 "$PGPASSFILE"

TS="$(date -u +%Y%m%dT%H%M%SZ)"
CADENA="$(cat "$BACKUP_DIR/CADENA_ACTUAL" 2>/dev/null || true)"

ultimo_backup() {
  ls -d "$BACKUP_DIR/$CADENA"/[0-9][0-9]-* 2>/dev/null | grep -v '\.tmp$' | sort | tail -1
}

if [[ "$TIPO" == "incr" ]] && { [[ -z "$CADENA" ]] || [[ -z "$(ultimo_backup)" ]]; }; then
  echo "[backup] No existe un backup completo previo: se hara un backup COMPLETO."
  TIPO="full"
fi

if [[ "$TIPO" == "full" ]]; then
  CADENA="cadena-$TS"
  mkdir -p "$BACKUP_DIR/$CADENA"
  DEST="$BACKUP_DIR/$CADENA/00-full-$TS"
  echo "[backup] Backup COMPLETO -> $DEST"
  pg_basebackup -D "$DEST.tmp" -Fp -X stream -c fast --no-password \
                -l "pepicloud full $TS" --progress
  mv "$DEST.tmp" "$DEST"
  echo "$CADENA" > "$BACKUP_DIR/CADENA_ACTUAL"
elif [[ "$TIPO" == "incr" ]]; then
  PREV="$(ultimo_backup)"
  N=$(( 10#$(basename "$PREV" | cut -c1-2) + 1 ))
  DEST="$BACKUP_DIR/$CADENA/$(printf '%02d' "$N")-incr-$TS"
  echo "[backup] Backup INCREMENTAL -> $DEST"
  echo "[backup]   base: $PREV/backup_manifest"
  pg_basebackup -D "$DEST.tmp" -Fp -X stream -c fast --no-password \
                --incremental="$PREV/backup_manifest" -l "pepicloud incr $TS" --progress
  mv "$DEST.tmp" "$DEST"
else
  echo "Uso: backup.sh full|incr" >&2
  exit 2
fi

TAM="$(du -sh "$DEST" | cut -f1)"
echo "$TS  $TIPO  $CADENA  $(basename "$DEST")  $TAM" >> "$BACKUP_DIR/historial.log"
echo "[backup] OK ($TAM) -> $(basename "$DEST")"
