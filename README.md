# PepiCloud · Prototipo de gestión documental clínica (Taller Práctico #2)

Implementación a escala, **on-premise**, de la arquitectura de PepiCloud con Docker Compose, PostgreSQL y LocalStack.
Cubre el flujo completo de un documento médico: **recepción → cifrado → almacenamiento (2 copias activo-activo + backup) → consulta → recuperación ante fallas → eliminación controlada después de la retención**.

## Arquitectura

```
                         ┌──────────────────────────── red docker "pepinet" ───────────────────────────────┐
  Navegador ──HTTP:8080──▶  api (FastAPI + interfaz web)                                                   │
                         │   │  1. cifra (AES-256-GCM, data key de KMS)                                     │
                         │   │  2. escribe EN PARALELO ───────────┬──────────────────────┐                 │
                         │   │                                    ▼                      ▼                 │
                         │   │                         s3-primaria (LocalStack)  s3-secundaria (LocalStack)│
                         │   │                         copia operativa A          copia operativa B        │
                         │   │                         Object Lock COMPLIANCE     Object Lock COMPLIANCE   │
                         │   │  3. metadatos + referencias          ▲                      ▲                │
                         │   ▼                                      └─── lee / repara ─────┤                │
                         │  db (PostgreSQL 17) ◀──────────── worker-backup (proceso independiente)         │
                         │   │  personas, tipos,                     │ backup documental asíncrono          │
                         │   │  documentos, copias,                  ▼                                     │
                         │   │  ubicaciones, auditoría      s3-backup (LocalStack) · backup independiente  │
                         │   │                                                                             │
                         │   └─ replicación ─▶ db-backup (pg_basebackup completo + incrementales)         │
                         │                      volumen pg_backups ──▶ db-restore (prueba de restauración) │
                         │  kms (LocalStack KMS) · llave maestra (material desde Docker secret)            │
                         └─────────────────────────────────────────────────────────────────────────────────┘
```

| Contenedor | Imagen | Función |
|---|---|---|
| `db` | postgres:17 | Información estructurada (sin BLOBs). Trigger de inmutabilidad. |
| `kms` | localstack 4.14 (KMS) | Llave maestra para cifrado de sobre. |
| `s3-primaria`, `s3-secundaria` | localstack 4.14 (S3) | Las **2 copias operativas activo-activo**, en nodos independientes. |
| `s3-backup` | localstack 4.14 (S3) | **Backup documental** independiente (no es copia activa). |
| `api` | pepicloud-api (FastAPI) | API REST + 2 interfaces web (Pacientes, Documentos) + panel de estado. |
| `worker-backup` | pepicloud-api | Proceso aparte: backup documental, verificación periódica y auto-reparación. |
| `db-backup` | postgres:17 | Backup completo inicial + incrementales (`pg_basebackup --incremental`). |
| `db-restore` | postgres:17 | Perfil `restore`: reconstruye una BD nueva desde los backups (`pg_combinebackup`). |

## Requisitos del taller → implementación

| # | Requisito | Cómo se cumple |
|---|---|---|
| 1 | Documentos asociados a persona, tipo, info básica y referencia | Tablas `personas`, `tipos_documento`, `documentos`, `copias_documento`. Varios documentos por persona. |
| 2 | PostgreSQL, sin BLOB | Solo metadatos; el archivo vive en S3. La referencia es `bucket + clave_objeto + version_id` por copia, y la tabla `ubicaciones_almacenamiento` define las ubicaciones lógicas (endpoint + bucket). |
| 3 | Almacenamiento de objetos, 2 copias activo-activo + 1 backup | Escritura **en paralelo** a 2 nodos LocalStack S3 independientes (quórum configurable, por defecto 2); el `worker-backup` copia a un tercer nodo. Claves organizadas por paciente: `pacientes/<id_persona>/<tipo>/<id_documento>.enc`. Metadatos del objeto también guardan persona, tipo, hash y data key envuelta. |
| 4 | Disponibilidad y recuperación | Lectura con failover PRIMARIA → SECUNDARIA → BACKUP (cabecera `X-PepiCloud-Servido-Desde`). Si una copia se pierde, se reconstruye desde otra sana sin volver a cargar el archivo (botón *Verificar/reparar* o automático cada 30 s). |
| 5 | Respaldo de la BD: completo + incrementales + otra ubicación + prueba de restauración | Backups físicos nativos de PostgreSQL 17 en el volumen `pg_backups` (solo lo monta `db-backup`). Restauración con `pg_combinebackup` en una instancia nueva (`db-restore`) y escenario de desastre total (`06-desastre-db.sh`). |
| 6 | Cifrado en reposo + secretos fuera de código e imágenes | Cifrado de sobre AES-256-GCM con data key por documento generada por KMS. Credenciales generadas en `./secrets` y montadas como **Docker secrets**; `.dockerignore` y `.gitignore` las excluyen. |
| 7 | Inmutabilidad 30 min, incluso para admin | **S3 Object Lock modo COMPLIANCE** (ni el root del almacenamiento puede borrar ni acortar la retención) + `If-None-Match:*` (no se puede sobrescribir) + **trigger en PostgreSQL** (ni el superusuario puede borrar ni modificar el registro) + validación en la API. Después de los 30 min el **administrador** (token) puede eliminar. |
| 8 | Docker/Compose, PostgreSQL, LocalStack | Todo se levanta con `docker compose up`. |

## Puesta en marcha (Windows + Docker Desktop + Ubuntu/WSL)

1. Docker Desktop → *Settings → Resources → WSL integration*: activar Ubuntu. Se recomienda asignar ≥ 6 GB de RAM.
2. Descomprimir el proyecto **dentro de Ubuntu** (por ejemplo `~/pepicloud`) y abrir una terminal ahí:

```bash
bash scripts/demo/00-levantar.sh      # genera secretos, construye y levanta todo
```

3. Abrir http://localhost:8080 (Estado del sistema) · `/pacientes.html` · `/documentos.html`.
   El token de administrador está en `secrets/admin_token.txt`.

Comandos útiles:

```bash
docker compose ps                         # estado de los contenedores
docker compose logs -f worker-backup      # backup documental y reparaciones
docker compose logs -f db-backup          # backups de PostgreSQL
docker compose down                       # apagar (conserva volúmenes)
docker compose down -v                    # apagar y BORRAR todos los datos
```

Para ensayar la demo sin esperar 30 minutos: crear un archivo `.env` con `RETENCION_MINUTOS=3` y ejecutar `docker compose up -d`. Para la sustentación oficial, dejarlo en 30.

## Guion de demostración

Ver **[GUION_DEMOSTRACION.md](GUION_DEMOSTRACION.md)**. Resumen:

| Script | Demuestra |
|---|---|
| `01-datos-prueba.sh` | Pacientes, varios documentos por paciente, relación en la BD |
| `02-copias-y-failover.sh` | 2 copias activo-activo + backup; caída de la primaria, caída de ambas, pérdida y reparación |
| `03-cifrado-en-reposo.sh` | Objeto crudo cifrado en el bucket, metadatos, llave KMS, sin BLOB en la BD |
| `04-inmutabilidad.sh` / `--despues` | Rechazo de borrado/modificación en API, BD y S3 (incluso admin/root) y borrado tras la retención |
| `05-backup-y-restauracion-db.sh` | Backup completo + incrementales y restauración comprobada en una BD nueva |
| `06-desastre-db.sh` | Pérdida total del volumen de la BD y recuperación desde los backups |
| `07-secretos.sh` | Secretos fuera del código y de las imágenes |

## Decisiones de diseño (lo que no estaba explícito)

- **"Almacenadas de manera independiente"**: cada copia está en un contenedor LocalStack distinto (proceso, red y memoria propios), no en dos buckets del mismo servidor. Si se cae un nodo, el otro sigue respondiendo.
- **Activo-activo**: ambas copias reciben la escritura al mismo tiempo y ambas pueden atender lecturas (`ESTRATEGIA_LECTURA=round-robin` reparte las lecturas). Por defecto se lee primero la primaria, como pide el enunciado.
- **Quórum de escritura = 2**: si un nodo operativo está caído, la carga se rechaza, para garantizar siempre 2 copias. Con `QUORUM_ESCRITURA=1` se acepta y el worker completa la copia faltante cuando el nodo vuelve.
- **Backup independiente**: lo escribe otro proceso (`worker-backup`), de forma asíncrona, en otro nodo, y no participa en las lecturas normales; solo se usa si las 2 copias operativas fallan.
- **KMS en su propio nodo**: si la llave estuviera en el nodo primario, al caer este no se podría descifrar la copia secundaria.
- **Llave KMS determinística**: LocalStack Community no persiste estado; la llave se recrea en cada arranque con el mismo id y material (tomado del Docker secret), así los documentos siguen siendo descifrables.
- **Borrado real**: se elimina cada versión por `VersionId` (un `DELETE` sin versión solo crea un *delete marker* y el objeto sigue existiendo).
- **Claves de objeto sin datos personales**: se usan UUID, nunca nombres ni cédulas.

## Limitaciones conocidas

- Se usa `localstack/localstack:4.14` porque desde marzo de 2026 las versiones nuevas exigen un *auth token*. Esa versión no persiste datos entre reinicios. En la demo se aprovecha esto para simular la pérdida total de un nodo.
- LocalStack Community no aplica IAM: las credenciales distintas por nodo (`secrets/aws_credentials.ini`) muestran la práctica correcta, pero LocalStack no las valida.
- Con `QUORUM_ESCRITURA=2`, si una carga falla parcialmente, la copia que sí se escribió queda bloqueada 30 min (Object Lock) sin referencia en la BD.
