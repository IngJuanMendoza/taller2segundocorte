#!/bin/bash
# Funciones comunes de los scripts de demostracion (ejecutar desde Ubuntu/WSL)
set -euo pipefail
RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$RAIZ"
API="${API:-http://localhost:${API_PORT:-8080}}"
TOKEN="$(cat "$RAIZ/secrets/admin_token.txt" 2>/dev/null || true)"
EVID="$RAIZ/evidencias"
mkdir -p "$EVID"

AZUL='\033[1;36m'; VERDE='\033[1;32m'; AMARILLO='\033[1;33m'; ROJO='\033[1;31m'; NC='\033[0m'
titulo() { echo; echo -e "${AZUL}════════════════════════════════════════════════════════════════${NC}"; echo -e "${AZUL}  $*${NC}"; echo -e "${AZUL}════════════════════════════════════════════════════════════════${NC}"; }
paso()   { echo; echo -e "${AMARILLO}▶ $*${NC}"; }
ok()     { echo -e "${VERDE}✔ $*${NC}"; }
mal()    { echo -e "${ROJO}✘ $*${NC}"; }
pausa()  { if [[ "${SIN_PAUSA:-0}" != "1" ]]; then read -rp "   [Enter para continuar] " _; fi; }
json()   { python3 -m json.tool 2>/dev/null || cat; }
# campo "copias.0.estado" -> navega el JSON de stdin
campo()  { python3 -c "
import json,sys
d=json.load(sys.stdin)
for k in sys.argv[1].split('.'):
    d=d[int(k)] if k.isdigit() else d[k]
print(d)" "$1"; }
sql()    { docker compose exec -T db psql -U postgres -d pepicloud -v ON_ERROR_STOP=1 "$@"; }

# Devuelve el id del documento mas reciente (o el pasado como $1)
documento_reciente() {
  if [[ -n "${1:-}" ]]; then echo "$1"; return; fi
  sql -Atc "SELECT id FROM documentos WHERE estado='ACTIVO' ORDER BY creado_en DESC LIMIT 1"
}

descargar() {  # $1=id  $2=archivo destino
  curl -s -D "$EVID/cabeceras.txt" -o "$2" "$API/api/documentos/$1/descargar"
  local desde intentos
  desde="$(grep -i '^x-pepicloud-servido-desde' "$EVID/cabeceras.txt" | cut -d' ' -f2 | tr -d '\r')"
  intentos="$(grep -i '^x-pepicloud-intentos' "$EVID/cabeceras.txt" | cut -d' ' -f2 | tr -d '\r')"
  if [[ -n "$desde" ]]; then
    ok "Documento recuperado. Servido desde: ${desde}   (intentos: ${intentos})"
    echo "   sha256 descargado: $(sha256sum "$2" | cut -c1-64)"
  else
    mal "No se pudo recuperar el documento:"; cat "$2"; echo
  fi
}

esperar_salud() {
  paso "Esperando a que la API responda en $API ..."
  for _ in $(seq 1 90); do
    if curl -sf "$API/api/salud" >/dev/null 2>&1; then ok "API arriba"; return 0; fi
    sleep 2
  done
  mal "La API no respondio"; return 1
}
