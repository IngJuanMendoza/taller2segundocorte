#!/bin/bash
# Requisito 5: respaldo de PostgreSQL (completo + incrementales) y PRUEBA DE RESTAURACION
# en una instancia nueva e independiente (db-restore).
source "$(dirname "$0")/comun.sh"
crear() { curl -s -X POST "$API/api/personas" -H 'Content-Type: application/json' \
          -d "{\"tipo_identificacion\":\"CC\",\"numero_identificacion\":\"$1\",\"nombres\":\"$2\",\"apellidos\":\"Prueba Backup\"}" >/dev/null; }
SUF="$(date +%H%M%S)"

titulo "Backup de PostgreSQL: completo inicial + incrementales + restauracion"

paso "1. Backups existentes (volumen pg_backups, distinto al volumen de la BD en operacion)"
docker compose exec -T db-backup bash -c 'cat /backups/pg/historial.log 2>/dev/null || echo "(aun no hay)"'
docker compose exec -T db-backup bash -c '[ -s /backups/pg/CADENA_ACTUAL ] || bash /scripts/backup.sh full'
pausa

paso "2. Se registra un paciente y se toma un backup INCREMENTAL (solo cambios desde el anterior)"
crear "INC1$SUF" "Antes-del-incremental-1"
docker compose exec -T db-backup bash /scripts/backup.sh incr
pausa

paso "3. Otro cambio y un segundo INCREMENTAL"
crear "INC2$SUF" "Antes-del-incremental-2"
docker compose exec -T db-backup bash /scripts/backup.sh incr
docker compose exec -T db-backup bash -c 'cd /backups/pg/$(cat /backups/pg/CADENA_ACTUAL) && du -sh * && echo && tail -5 /backups/pg/historial.log'
echo "   -> Los incrementales pesan mucho menos que el completo: solo guardan bloques modificados."
pausa

paso "4. Un cambio POSTERIOR al ultimo backup (NO deberia aparecer en la restauracion)"
crear "SINBK$SUF" "Despues-del-ultimo-backup"
pausa

paso "5. Restauracion: se combina completo + incrementales en una BD NUEVA (contenedor db-restore)"
docker compose --profile restore rm -sf db-restore >/dev/null 2>&1 || true
docker volume rm pepicloud_pg_restore_data >/dev/null 2>&1 || true
docker compose --profile restore up -d db-restore
for _ in $(seq 1 60); do
  docker compose --profile restore exec -T db-restore pg_isready -U postgres -q 2>/dev/null && break; sleep 2
done
docker compose --profile restore logs db-restore | grep '\[restore\]'
pausa

paso "6. Comparacion PRODUCCION vs RESTAURADA"
Q="SELECT (SELECT count(*) FROM personas) AS personas, (SELECT count(*) FROM documentos) AS documentos,
          (SELECT count(*) FROM copias_documento) AS copias, (SELECT count(*) FROM auditoria) AS auditoria"
echo "   PRODUCCION:";  sql -c "$Q"
echo "   RESTAURADA:";  docker compose --profile restore exec -T db-restore psql -U postgres -d pepicloud -c "$Q"
echo "   Pacientes de esta prueba en la BD RESTAURADA:"
docker compose --profile restore exec -T db-restore psql -U postgres -d pepicloud -c \
  "SELECT numero_identificacion, nombres FROM personas WHERE numero_identificacion LIKE '%$SUF' ORDER BY creado_en"
ok "Estan los cambios cubiertos por los backups (INC1, INC2); falta el posterior al ultimo backup (SINBK) -> esperado"
echo
echo "Para apagar la instancia de prueba: docker compose --profile restore stop db-restore"
