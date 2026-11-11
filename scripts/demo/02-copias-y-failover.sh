#!/bin/bash
# Requisitos 3 y 4: 2 copias activo-activo + backup; perdida/indisponibilidad de copias.
# Uso: bash scripts/demo/02-copias-y-failover.sh [documento_id]
source "$(dirname "$0")/comun.sh"
DOC="$(documento_reciente "${1:-}")"
CLAVE="$(sql -Atc "SELECT clave_objeto FROM documentos WHERE id='$DOC'")"

titulo "Copias activo-activo, failover y recuperacion · documento $DOC"

paso "1. El mismo objeto existe en los 3 nodos independientes (cada uno es un contenedor LocalStack distinto)"
for s in s3-primaria:pepicloud-docs-primaria s3-secundaria:pepicloud-docs-secundaria s3-backup:pepicloud-backup-documental; do
  echo "   --- ${s%%:*}"
  docker compose exec -T "${s%%:*}" awslocal s3api list-object-versions --bucket "${s##*:}" --prefix "$CLAVE" \
     --query 'Versions[].{Key:Key,VersionId:VersionId,Size:Size}' --output table
done
pausa

paso "2. Lectura normal (ambas copias activas)"
descargar "$DOC" "$EVID/descarga_normal.bin"
pausa

paso "3. INDISPONIBILIDAD de la copia PRIMARIA: docker compose stop s3-primaria"
docker compose stop s3-primaria
descargar "$DOC" "$EVID/descarga_sin_primaria.bin"
echo "   -> El documento se recupera de la copia SECUNDARIA sin volver a cargar el archivo."
pausa

paso "4. Se pierden LAS DOS copias operativas: docker compose stop s3-secundaria"
docker compose stop s3-secundaria
descargar "$DOC" "$EVID/descarga_desde_backup.bin"
echo "   -> Con las dos copias operativas caidas, el documento se recupera del BACKUP documental."
cmp -s "$EVID/descarga_normal.bin" "$EVID/descarga_desde_backup.bin" && ok "El archivo recuperado es identico al original (mismo SHA-256)"
pausa

paso "5. Los nodos vuelven, pero VACIOS: LocalStack no persiste estado, asi que al reiniciar"
echo "   se PERDIERON las dos copias operativas. Solo sobrevive el backup documental."
docker compose rm -sf s3-primaria >/dev/null
docker compose up -d --wait s3-primaria s3-secundaria
echo "   Versiones del documento en el bucket primario recreado:"
docker compose exec -T s3-primaria awslocal s3api list-object-versions --bucket pepicloud-docs-primaria \
   --prefix "$CLAVE" --query 'length(Versions || `[]`)' || true
curl -s "$API/api/documentos/$DOC" | python3 -c "import json,sys;[print('   ',c['ubicacion'],c['estado']) for c in json.load(sys.stdin)['copias']]"
pausa

paso "6. Verificacion y reparacion: la copia perdida se reconstruye desde otra copia sana"
echo "   (el worker-backup lo hace solo cada 30 s; aqui lo forzamos por la API)"
curl -s -X POST "$API/api/documentos/$DOC/verificar" | python3 -c "import json,sys;[print('   ',r) for r in json.load(sys.stdin)['reporte']]"
docker compose exec -T s3-primaria awslocal s3api list-object-versions --bucket pepicloud-docs-primaria \
   --prefix "$CLAVE" --query 'Versions[].{Key:Key,VersionId:VersionId}' --output table
descargar "$DOC" "$EVID/descarga_reparada.bin"
ok "Copias operativas restablecidas: 2 activas + 1 backup"
