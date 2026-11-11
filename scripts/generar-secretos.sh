#!/bin/bash
# =============================================================================
#  Genera las credenciales/llaves de PepiCloud en ./secrets (fuera del codigo
#  y fuera de las imagenes). Se ejecuta una sola vez antes del primer arranque.
#  Usa --forzar para regenerarlas (OJO: los documentos ya cifrados con la llave
#  KMS anterior dejarian de poder descifrarse).
# =============================================================================
set -euo pipefail
cd "$(dirname "$0")/.."
DIR=secrets
mkdir -p "$DIR"

if [[ -f "$DIR/kms_key_material.txt" && "${1:-}" != "--forzar" ]]; then
  echo "Los secretos ya existen en ./$DIR (use --forzar para regenerarlos)."
  exit 0
fi

aleatorio() { head -c 2048 /dev/urandom | tr -dc 'A-Za-z0-9' | head -c "$1"; }
mayus()     { head -c 2048 /dev/urandom | tr -dc 'A-Z0-9' | head -c "$1"; }

umask 022
aleatorio 32 > "$DIR/db_superuser_password.txt"
aleatorio 32 > "$DIR/db_app_password.txt"
aleatorio 32 > "$DIR/db_replication_password.txt"
aleatorio 40 > "$DIR/admin_token.txt"
head -c 32 /dev/urandom | base64 | tr -d '\n' > "$DIR/kms_key_material.txt"   # AES-256 (llave maestra)

{
  for perfil in primaria secundaria backup kms; do
    echo "[$perfil]"
    echo "aws_access_key_id = PEPI$(mayus 16)"
    echo "aws_secret_access_key = $(aleatorio 40)"
    echo
  done
} > "$DIR/aws_credentials.ini"

echo "Secretos generados en ./$DIR:"
ls -1 "$DIR"
echo
echo "Token de administrador (para eliminar documentos desde la interfaz):"
cat "$DIR/admin_token.txt"; echo
