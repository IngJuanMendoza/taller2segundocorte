#!/bin/bash
# Escenario de DESASTRE: se pierde por completo el volumen de la BD en operacion
# y se recupera desde los backups (completo + incrementales).
# ADVERTENCIA: borra el volumen pepicloud_pg_data. Los cambios posteriores al ultimo backup se pierden.
source "$(dirname "$0")/comun.sh"

titulo "Recuperacion ante desastre de PostgreSQL"
paso "0. Backup incremental de cierre (para no perder lo ultimo)"
docker compose exec -T db-backup bash /scripts/backup.sh incr
ANTES="$(sql -Atc "SELECT count(*)||' personas / '||(SELECT count(*) FROM documentos)||' documentos' FROM personas")"
echo "   Antes del desastre: $ANTES"
read -rp "   Esto ELIMINA el volumen de datos de PostgreSQL. Escriba SI para continuar: " r
[[ "$r" == "SI" ]] || exit 1

paso "1. DESASTRE: se detiene la BD y se BORRA su volumen de datos"
docker compose stop api worker-backup db-backup db
docker compose rm -f db >/dev/null
docker volume rm pepicloud_pg_data
docker volume create pepicloud_pg_data >/dev/null
ok "Volumen de datos eliminado"

paso "2. RESTAURACION del volumen desde la cadena de backups (pg_combinebackup)"
docker run --rm --network pepinet -e SOLO_RESTAURAR=1 -e PGDATA=/var/lib/postgresql/data \
  -v pepicloud_pg_backups:/backups:ro -v pepicloud_pg_data:/var/lib/postgresql/data \
  -v "$RAIZ/db-backup:/scripts:ro" --entrypoint bash postgres:17 /scripts/restaurar.sh

paso "3. Se levanta de nuevo la solucion sobre la BD restaurada"
docker compose up -d db
docker compose up -d --wait db
docker compose up -d api worker-backup db-backup
esperar_salud
DESPUES="$(sql -Atc "SELECT count(*)||' personas / '||(SELECT count(*) FROM documentos)||' documentos' FROM personas")"
echo "   Antes:   $ANTES"
echo "   Despues: $DESPUES"
[[ "$ANTES" == "$DESPUES" ]] && ok "Informacion recuperada completamente desde los backups"

paso "4. Nueva cadena de backups (backup completo) sobre la BD restaurada"
docker compose exec -T db-backup bash /scripts/backup.sh full
