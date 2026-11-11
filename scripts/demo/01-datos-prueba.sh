#!/bin/bash
# Crea pacientes de prueba y les sube varios documentos medicos.
source "$(dirname "$0")/comun.sh"

titulo "Datos de prueba: pacientes y documentos"
crear_persona() {
  curl -s -X POST "$API/api/personas" -H 'Content-Type: application/json' -d "$1"
}
paso "Creando pacientes"
P1=$(crear_persona '{"tipo_identificacion":"CC","numero_identificacion":"1020304050","nombres":"Laura Sofía","apellidos":"Martínez Ruiz","fecha_nacimiento":"1988-03-14","sexo":"F","correo":"laura@example.com"}')
P2=$(crear_persona '{"tipo_identificacion":"CC","numero_identificacion":"79876543","nombres":"Jorge Andrés","apellidos":"Gómez Peña","fecha_nacimiento":"1975-11-02","sexo":"M"}')
for P in "$P1" "$P2"; do echo "$P" | json | head -8; done
ID1=$(curl -s "$API/api/personas?q=1020304050" | campo 0.id)
ID2=$(curl -s "$API/api/personas?q=79876543" | campo 0.id)

paso "Generando archivos de ejemplo en ./evidencias"
cat > "$EVID/hemograma.txt" <<EOF
LABORATORIO CLINICO PEPICLOUD - RESULTADO
Paciente: CC 1020304050
Hemoglobina: 13.8 g/dL   Leucocitos: 7.200 /uL   Plaquetas: 250.000 /uL
EOF
printf '%%PDF-1.4\n1 0 obj<<>>endobj\n%% Informe radiologico: torax sin hallazgos patologicos\n%%%%EOF\n' > "$EVID/rx_torax.pdf"
printf 'Formula medica: Acetaminofen 500 mg cada 8 horas por 3 dias\n' > "$EVID/formula.txt"

subir() { # persona tipo_id titulo archivo
  curl -s -X POST "$API/api/personas/$1/documentos" -F "tipo_documento_id=$2" -F "titulo=$3" \
       -F "fecha_documento=$(date +%F)" -F "archivo=@$4"
}
tipo() { curl -s "$API/api/tipos-documento" | python3 -c "import json,sys;print([t['id'] for t in json.load(sys.stdin) if t['codigo']=='$1'][0])"; }

paso "Subiendo varios documentos para la misma persona (y uno para otra)"
subir "$ID1" "$(tipo LAB)"  "Hemograma completo"  "$EVID/hemograma.txt" | json | head -20
subir "$ID1" "$(tipo IMG)"  "Rx de tórax"         "$EVID/rx_torax.pdf"  | campo clave_objeto
subir "$ID2" "$(tipo FORM)" "Fórmula médica"      "$EVID/formula.txt"   | campo clave_objeto

paso "Relacion persona -> documentos -> copias en PostgreSQL"
sql -c "SELECT p.numero_identificacion AS paciente, t.codigo AS tipo, d.titulo, u.codigo AS ubicacion,
               c.estado, left(c.version_id,12) AS version
        FROM documentos d JOIN personas p ON p.id=d.persona_id JOIN tipos_documento t ON t.id=d.tipo_documento_id
        JOIN copias_documento c ON c.documento_id=d.id JOIN ubicaciones_almacenamiento u ON u.id=c.ubicacion_id
        ORDER BY d.creado_en, u.prioridad_lectura"
echo "(la copia BACKUP pasa de PENDIENTE a DISPONIBLE en unos segundos: la hace el worker-backup)"
