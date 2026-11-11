#!/bin/bash
# Requisito 6 (parte 1): los documentos permanecen cifrados en reposo.
source "$(dirname "$0")/comun.sh"
DOC="$(documento_reciente "${1:-}")"
CLAVE="$(sql -Atc "SELECT clave_objeto FROM documentos WHERE id='$DOC'")"
VER="$(sql -Atc "SELECT c.version_id FROM copias_documento c JOIN ubicaciones_almacenamiento u ON u.id=c.ubicacion_id
                 WHERE c.documento_id='$DOC' AND u.codigo='PRIMARIA'")"

titulo "Cifrado en reposo · documento $DOC"

paso "1. Se descarga el objeto CRUDO directamente del bucket (sin pasar por la API)"
docker compose exec -T s3-primaria awslocal s3api get-object --bucket pepicloud-docs-primaria \
   --key "$CLAVE" --version-id "$VER" /tmp/crudo.bin >/dev/null
docker compose exec -T s3-primaria cat /tmp/crudo.bin > "$EVID/objeto_crudo_en_bucket.bin"
echo "   Primeros bytes del objeto almacenado (hexdump):"
od -A x -t x1z -N 96 "$EVID/objeto_crudo_en_bucket.bin" | sed 's/^/   /'
echo "   Comparacion con el archivo original descifrado por la API:"
curl -s -o "$EVID/descifrado.bin" "$API/api/documentos/$DOC/descargar"
head -c 200 "$EVID/descifrado.bin" | sed 's/^/   | /'; echo
pausa

paso "2. Metadatos del objeto: Object Lock + data key envuelta por KMS (no la llave en claro)"
docker compose exec -T s3-primaria awslocal s3api head-object --bucket pepicloud-docs-primaria \
   --key "$CLAVE" --version-id "$VER" \
   --query '{ObjectLockMode:ObjectLockMode,RetainUntil:ObjectLockRetainUntilDate,Metadata:Metadata}' | json
pausa

paso "3. La llave maestra vive en el servicio KMS (otro contenedor)"
docker compose exec -T kms awslocal kms describe-key --key-id alias/pepicloud-documentos \
   --query 'KeyMetadata.{KeyId:KeyId,Estado:KeyState,Uso:KeyUsage,Descripcion:Description}' | json
pausa

paso "4. En PostgreSQL no hay archivos (no BLOB): solo metadatos y referencias"
sql -c "SELECT titulo, nombre_archivo, tamano_bytes, clave_objeto, algoritmo_cifrado,
               octet_length(clave_datos_cifrada) AS bytes_data_key_envuelta
        FROM documentos WHERE id='$DOC'" -x
ok "El archivo en el almacenamiento es ilegible sin KMS; la API lo descifra solo al recuperarlo"
