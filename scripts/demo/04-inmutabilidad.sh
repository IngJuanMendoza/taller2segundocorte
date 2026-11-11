#!/bin/bash
# Requisito 7: inmutabilidad durante el periodo de retencion (30 min).
# Uso:  bash scripts/demo/04-inmutabilidad.sh [documento_id]            -> durante la retencion
#       bash scripts/demo/04-inmutabilidad.sh --despues [documento_id]  -> cuando ya vencio
source "$(dirname "$0")/comun.sh"
DESPUES=0
if [[ "${1:-}" == "--despues" ]]; then DESPUES=1; shift; fi
DOC="$(documento_reciente "${1:-}")"
CLAVE="$(sql -Atc "SELECT clave_objeto FROM documentos WHERE id='$DOC'")"
VER="$(sql -Atc "SELECT c.version_id FROM copias_documento c JOIN ubicaciones_almacenamiento u ON u.id=c.ubicacion_id
                 WHERE c.documento_id='$DOC' AND u.codigo='PRIMARIA'")"
HASTA="$(sql -Atc "SELECT retener_hasta FROM documentos WHERE id='$DOC'")"

if [[ $DESPUES == 1 ]]; then
  titulo "Vencido el periodo de retencion · documento $DOC"
  sql -c "SELECT now() AS ahora, retener_hasta, now() >= retener_hasta AS retencion_vencida FROM documentos WHERE id='$DOC'"
  paso "Un usuario SIN permisos intenta eliminar (debe ser rechazado por permisos)"
  curl -s -X DELETE "$API/api/documentos/$DOC" | json
  paso "El ADMINISTRADOR elimina el documento"
  curl -s -X DELETE -H "X-Admin-Token: $TOKEN" "$API/api/documentos/$DOC" | json
  paso "Verificacion: el objeto ya no existe en los buckets y el documento queda marcado ELIMINADO"
  docker compose exec -T s3-primaria awslocal s3api list-object-versions --bucket pepicloud-docs-primaria \
     --prefix "$CLAVE" --query 'length(Versions || `[]`)'
  sql -c "SELECT estado, eliminado_en, eliminado_por FROM documentos WHERE id='$DOC'"
  exit 0
fi

titulo "Inmutabilidad (retencion) · documento $DOC · protegido hasta $HASTA"
sha_antes="$(sql -Atc "SELECT sha256_original FROM documentos WHERE id='$DOC'")"

paso "1. El ADMINISTRADOR intenta eliminar por la API -> rechazado (HTTP 423)"
curl -s -w '   HTTP %{http_code}\n' -X DELETE -H "X-Admin-Token: $TOKEN" "$API/api/documentos/$DOC"
pausa

paso "2. El admin FUERZA la eliminacion saltando la validacion de la API -> la BD y S3 tambien la rechazan"
curl -s -X DELETE -H "X-Admin-Token: $TOKEN" "$API/api/documentos/$DOC?omitir_validacion_app=true" | json
pausa

paso "3. Intento de MODIFICACION (reemplazar el archivo) -> rechazado en API, BD y S3"
echo "contenido alterado" > "$EVID/alterado.txt"
curl -s -X PUT -H "X-Admin-Token: $TOKEN" -F "archivo=@$EVID/alterado.txt" \
     "$API/api/documentos/$DOC/archivo?probar_capas=true" | json
pausa

paso "4. Acceso DIRECTO al almacenamiento con privilegios maximos (awslocal = root de S3)"
echo "   a) delete-object de la version protegida, incluso con --bypass-governance-retention:"
docker compose exec -T s3-primaria awslocal s3api delete-object --bucket pepicloud-docs-primaria \
   --key "$CLAVE" --version-id "$VER" --bypass-governance-retention 2>&1 | sed 's/^/      /' || true
echo "   b) acortar la retencion (put-object-retention):"
docker compose exec -T s3-primaria awslocal s3api put-object-retention --bucket pepicloud-docs-primaria \
   --key "$CLAVE" --version-id "$VER" --bypass-governance-retention \
   --retention "{\"Mode\":\"COMPLIANCE\",\"RetainUntilDate\":\"$(date -u -d '+10 seconds' +%FT%TZ)\"}" 2>&1 | sed 's/^/      /' || true
echo "   c) configuracion de retencion vigente del objeto:"
docker compose exec -T s3-primaria awslocal s3api get-object-retention --bucket pepicloud-docs-primaria \
   --key "$CLAVE" --version-id "$VER" | sed 's/^/      /'
pausa

paso "5. SUPERUSUARIO de PostgreSQL intenta borrar/modificar el registro -> trigger lo impide"
sql -c "DELETE FROM documentos WHERE id='$DOC'" 2>&1 | sed 's/^/   /' || true
sql -c "UPDATE documentos SET titulo='alterado' WHERE id='$DOC'" 2>&1 | sed 's/^/   /' || true
pausa

paso "6. El documento sigue disponible y SIN cambios"
descargar "$DOC" "$EVID/despues_de_intentos.bin"
echo "   sha256 registrado:  $sha_antes"
[[ "$(sha256sum "$EVID/despues_de_intentos.bin" | cut -c1-64)" == "$sha_antes" ]] && ok "Integridad intacta"
echo
echo "Cuando venza la retencion ($HASTA) ejecute:  bash scripts/demo/04-inmutabilidad.sh --despues $DOC"
