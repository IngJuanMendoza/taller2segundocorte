#!/bin/bash
# Genera secretos (si no existen), construye y levanta toda la solucion.
source "$(dirname "$0")/comun.sh"

titulo "PepiCloud · Despliegue on-premise con Docker Compose"
paso "1. Generar credenciales y llaves (fuera del codigo y de las imagenes)"
bash scripts/generar-secretos.sh

paso "2. Construir la imagen de la API/worker y levantar los contenedores"
docker compose up -d --build

esperar_salud
paso "3. Estado de los contenedores"
docker compose ps --format 'table {{.Name}}\t{{.Service}}\t{{.Status}}'

paso "4. Salud de los componentes vista por la API"
curl -s "$API/api/salud" | json

ok "Interfaz web: $API   (Pacientes: $API/pacientes.html · Documentos: $API/documentos.html)"
echo "   Token admin (para eliminar): $TOKEN"
