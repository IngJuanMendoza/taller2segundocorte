#!/bin/bash
# -----------------------------------------------------------------------------
# Se ejecuta UNA vez, cuando el volumen de datos de PostgreSQL esta vacio.
# Crea los roles de la aplicacion y de replicacion leyendo las contrasenas de
# Docker secrets (nunca escritas en el codigo ni en la imagen).
# -----------------------------------------------------------------------------
set -euo pipefail

APP_PASS="$(tr -d '\r\n' < /run/secrets/db_app_password)"
REPL_PASS="$(tr -d '\r\n' < /run/secrets/db_replication_password)"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
     -v app_pass="$APP_PASS" -v repl_pass="$REPL_PASS" <<'EOSQL'
-- Rol de la aplicacion: NO es superusuario ni duenio de las tablas
CREATE ROLE pepicloud_app LOGIN PASSWORD :'app_pass';
-- Rol exclusivo para backups fisicos (pg_basebackup por protocolo de replicacion)
CREATE ROLE replicador LOGIN REPLICATION PASSWORD :'repl_pass';
EOSQL

# Permitir conexiones de replicacion (pg_basebackup) desde la red de Docker
echo "host replication replicador all scram-sha-256" >> "$PGDATA/pg_hba.conf"
echo "[init] roles pepicloud_app y replicador creados"
