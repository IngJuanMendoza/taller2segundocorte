#!/bin/bash
# Requisito 6 (parte 2): credenciales fuera del codigo fuente y fuera de las imagenes.
source "$(dirname "$0")/comun.sh"
titulo "Gestion de secretos"

paso "1. Los secretos se montan en tiempo de ejecucion como Docker secrets (/run/secrets)"
docker compose exec -T api ls -l /run/secrets

paso "2. Las variables de entorno solo contienen RUTAS a los secretos, no los valores"
docker compose exec -T api env | grep -E '_FILE|CREDENTIALS' | sort

paso "3. La imagen no contiene secretos: configuracion de la imagen y busqueda del valor real"
docker image inspect pepicloud-api:1.0 --format '{{range .Config.Env}}{{println .}}{{end}}' | sed 's/^/   /'
for s in db_app_password admin_token; do
  V="$(cat "secrets/$s.txt")"
  if docker run --rm --entrypoint sh pepicloud-api:1.0 -c "grep -rqF '$V' /srv /etc 2>/dev/null"; then
    mal "El valor de $s aparece dentro de la imagen"
  else
    ok "El valor de $s NO aparece dentro de la imagen"
  fi
  if grep -rqF "$V" api db localstack db-backup docker-compose.yml; then mal "$s esta en el codigo"; else ok "$s no esta en el codigo fuente"; fi
done
docker run --rm --entrypoint sh pepicloud-api:1.0 -c 'ls /run/secrets 2>&1 | sed "s/^/   imagen sin montar secretos: /"'

paso "4. Busqueda de credenciales escritas en el codigo"
grep -rniE "(password|secret|token)\s*=\s*['\"][^'\"]{6,}" api/app db localstack db-backup || ok "No hay credenciales quemadas en el codigo"
echo "   (las de 'test' en localstack/init-* son las credenciales locales internas de LocalStack dentro de su propio contenedor)"

paso "5. Los secretos no se versionan ni entran al contexto de build"
cat .gitignore | sed 's/^/   .gitignore: /' | head -4
cat api/.dockerignore | sed 's/^/   .dockerignore: /'
