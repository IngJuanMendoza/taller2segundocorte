"""PepiCloud API - gestion documental clinica (FastAPI)."""
from __future__ import annotations

import hmac
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import psycopg
from fastapi import FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr, Field

from . import almacenamiento as alm
from . import cifrado, config, replicacion
from .db import auditar, auditar_aparte, conexion

app = FastAPI(title="PepiCloud - Gestion documental clinica", version="1.0")
STATIC = Path(__file__).resolve().parent.parent / "static"


def ahora() -> datetime:
    return datetime.now(timezone.utc)


def es_admin(token: str | None) -> bool:
    return bool(token) and hmac.compare_digest(token, config.admin_token())


def error(status: int, mensaje: str, **extra):
    return JSONResponse(status_code=status, content={"error": mensaje, **extra})


# =============================================================== SALUD / ESTADO
@app.get("/api/salud")
def salud():
    estado = {"api": "ARRIBA", "hora_servidor": ahora().isoformat()}
    try:
        with conexion() as conn:
            conn.execute("SELECT 1")
            ubic = alm.cargar_ubicaciones(conn)
            estado["base_datos"] = "ARRIBA"
            resumen = conn.execute(
                """SELECT u.codigo, c.estado, count(*) AS n FROM copias_documento c
                   JOIN ubicaciones_almacenamiento u ON u.id=c.ubicacion_id
                   JOIN documentos d ON d.id=c.documento_id AND d.estado='ACTIVO'
                   GROUP BY 1,2 ORDER BY 1,2""").fetchall()
    except Exception as exc:  # noqa: BLE001
        estado["base_datos"] = f"ABAJO ({type(exc).__name__})"
        return estado
    estado["kms"] = "ARRIBA" if cifrado.kms_disponible() else "ABAJO"
    estado["almacenamiento"] = [
        {"codigo": u.codigo, "rol": u.rol, "endpoint": u.endpoint_url, "bucket": u.bucket, **alm.salud(u)}
        for u in ubic]
    estado["copias"] = resumen
    estado["config"] = {"retencion_minutos": config.RETENCION_MINUTOS,
                        "quorum_escritura": config.QUORUM_ESCRITURA,
                        "estrategia_lectura": config.ESTRATEGIA_LECTURA}
    return estado


@app.get("/api/tipos-documento")
def tipos_documento():
    with conexion() as conn:
        return conn.execute("SELECT id, codigo, nombre, descripcion FROM tipos_documento ORDER BY nombre").fetchall()


@app.get("/api/ubicaciones")
def ubicaciones():
    with conexion() as conn:
        return conn.execute("SELECT * FROM ubicaciones_almacenamiento ORDER BY prioridad_lectura").fetchall()


# ===================================================================== PERSONAS
class PersonaIn(BaseModel):
    tipo_identificacion: str = Field(pattern="^(CC|TI|CE|PA|RC)$")
    numero_identificacion: str = Field(min_length=3, max_length=20, pattern=r"^[A-Za-z0-9-]+$")
    nombres: str = Field(min_length=1, max_length=100)
    apellidos: str = Field(min_length=1, max_length=100)
    fecha_nacimiento: date | None = None
    sexo: str | None = Field(default=None, pattern="^(F|M|I)$")
    telefono: str | None = Field(default=None, max_length=20)
    correo: EmailStr | None = None


@app.post("/api/personas", status_code=201)
def crear_persona(p: PersonaIn):
    try:
        with conexion() as conn:
            fila = conn.execute(
                """INSERT INTO personas (tipo_identificacion, numero_identificacion, nombres, apellidos,
                                         fecha_nacimiento, sexo, telefono, correo)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
                (p.tipo_identificacion, p.numero_identificacion.strip(), p.nombres.strip(),
                 p.apellidos.strip(), p.fecha_nacimiento, p.sexo, p.telefono, p.correo)).fetchone()
            auditar(conn, "CREAR_PERSONA", "OK", persona_id=fila["id"],
                    detalle={"identificacion": f"{p.tipo_identificacion} {p.numero_identificacion}"})
            return fila
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409, "Ya existe una persona con ese tipo y numero de identificacion")


@app.get("/api/personas")
def listar_personas(q: str | None = None, limite: int = Query(100, le=500)):
    with conexion() as conn:
        filtro, args = "", []
        if q:
            filtro = """WHERE p.numero_identificacion ILIKE %s OR p.nombres ILIKE %s OR p.apellidos ILIKE %s"""
            args = [f"%{q}%"] * 3
        return conn.execute(
            f"""SELECT p.*, count(d.id) FILTER (WHERE d.estado='ACTIVO') AS documentos
                FROM personas p LEFT JOIN documentos d ON d.persona_id = p.id
                {filtro} GROUP BY p.id ORDER BY p.creado_en DESC LIMIT %s""", [*args, limite]).fetchall()


@app.get("/api/personas/{persona_id}")
def obtener_persona(persona_id: uuid.UUID):
    with conexion() as conn:
        fila = conn.execute("SELECT * FROM personas WHERE id=%s", (persona_id,)).fetchone()
    if not fila:
        raise HTTPException(404, "Persona no encontrada")
    return fila


# =================================================================== DOCUMENTOS
def _documento_publico(conn, doc: dict) -> dict:
    copias = replicacion.copias_de(conn, doc["id"])
    restante = (doc["retener_hasta"] - ahora()).total_seconds()
    return {
        "id": doc["id"], "persona_id": doc["persona_id"], "tipo_codigo": doc["tipo_codigo"],
        "tipo_nombre": doc["tipo_nombre"], "titulo": doc["titulo"], "descripcion": doc["descripcion"],
        "fecha_documento": doc["fecha_documento"], "nombre_archivo": doc["nombre_archivo"],
        "tipo_contenido": doc["tipo_contenido"], "tamano_bytes": doc["tamano_bytes"],
        "sha256_original": doc["sha256_original"], "clave_objeto": doc["clave_objeto"],
        "algoritmo_cifrado": doc["algoritmo_cifrado"], "kms_key_id": doc["kms_key_id"],
        "retener_hasta": doc["retener_hasta"], "retencion_activa": restante > 0,
        "segundos_retencion_restantes": max(0, int(restante)), "estado": doc["estado"],
        "creado_en": doc["creado_en"], "eliminado_en": doc["eliminado_en"],
        "copias": [{"ubicacion": c["codigo"], "rol": c["rol"], "bucket": c["bucket"],
                    "clave_objeto": c["clave_objeto"], "version_id": c["version_id"],
                    "estado": c["estado"], "almacenado_en": c["almacenado_en"],
                    "verificado_en": c["verificado_en"], "detalle": c["detalle"]} for c in copias],
    }


@app.post("/api/personas/{persona_id}/documentos", status_code=201)
async def subir_documento(persona_id: uuid.UUID,
                          tipo_documento_id: int = Form(...),
                          titulo: str = Form(..., min_length=1, max_length=200),
                          descripcion: str | None = Form(None),
                          fecha_documento: date | None = Form(None),
                          archivo: UploadFile = File(...)):
    contenido = await archivo.read()
    if not contenido:
        raise HTTPException(400, "El archivo esta vacio")
    if len(contenido) > config.MAX_TAMANO_BYTES:
        raise HTTPException(413, f"El archivo supera {config.MAX_TAMANO_BYTES // 1048576} MB")

    with conexion() as conn:
        persona = conn.execute("SELECT id FROM personas WHERE id=%s", (persona_id,)).fetchone()
        tipo = conn.execute("SELECT id, codigo FROM tipos_documento WHERE id=%s", (tipo_documento_id,)).fetchone()
        ubic = alm.cargar_ubicaciones(conn)
    if not persona:
        raise HTTPException(404, "Persona no encontrada")
    if not tipo:
        raise HTTPException(400, "Tipo de documento invalido")

    doc_id = str(uuid.uuid4())
    # Organizacion logica dentro del bucket: una "carpeta" por paciente (por ID,
    # nunca por nombre o cedula) y dentro, por tipo de documento.
    clave = f"pacientes/{persona_id}/{tipo['codigo']}/{doc_id}.enc"
    retener_hasta = (ahora() + timedelta(minutes=config.RETENCION_MINUTOS)).replace(microsecond=0)
    sha_original = alm.sha256(contenido)

    # 1) Cifrado en reposo (antes de que el archivo salga de la API)
    blob, dk_envuelta, kms_arn = cifrado.cifrar(contenido, doc_id)
    doc_meta = {"id": doc_id, "persona_id": persona_id, "tipo_codigo": tipo["codigo"],
                "sha256_original": sha_original, "kms_key_id": kms_arn,
                "clave_datos_cifrada": dk_envuelta, "algoritmo_cifrado": "AES-256-GCM"}
    metadatos = replicacion.metadatos_objeto(doc_meta)

    # 2) Escritura activo-activo en las ubicaciones OPERATIVAS (en paralelo)
    operativas = [u for u in ubic if u.rol == "OPERATIVA"]
    resultados = alm.escribir_en_paralelo(operativas, clave, blob, retener_hasta, metadatos)
    exitosas = [c for c, r in resultados.items() if r["ok"]]
    if len(exitosas) < config.QUORUM_ESCRITURA:
        auditar_aparte("SUBIR_DOCUMENTO", "ERROR", persona_id=persona_id, documento_id=doc_id,
                       detalle={"motivo": "quorum de escritura no alcanzado", "resultados": resultados})
        return error(503, f"No se alcanzo el quorum de escritura ({len(exitosas)}/{config.QUORUM_ESCRITURA} "
                          "copias operativas). El documento NO fue registrado.", resultados=resultados)

    # 3) Registro de metadatos + referencias de cada copia en PostgreSQL
    with conexion() as conn:
        conn.execute(
            """INSERT INTO documentos (id, persona_id, tipo_documento_id, titulo, descripcion, fecha_documento,
                   nombre_archivo, tipo_contenido, tamano_bytes, sha256_original, clave_objeto,
                   kms_key_id, clave_datos_cifrada, retener_hasta)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (doc_id, persona_id, tipo_documento_id, titulo.strip(), descripcion, fecha_documento,
             archivo.filename or "documento", archivo.content_type or "application/octet-stream",
             len(contenido), sha_original, clave, kms_arn, dk_envuelta, retener_hasta))
        for u in ubic:
            r = resultados.get(u.codigo)
            if r and r["ok"]:
                conn.execute(
                    """INSERT INTO copias_documento (documento_id, ubicacion_id, clave_objeto, version_id, etag,
                           sha256_cifrado, estado, almacenado_en, verificado_en)
                       VALUES (%s,%s,%s,%s,%s,%s,'DISPONIBLE',now(),now())""",
                    (doc_id, u.id, clave, r["version_id"], r["etag"], r["sha256_cifrado"]))
            else:  # backup (asincrono) o copia operativa fallida -> la completa el worker
                conn.execute(
                    """INSERT INTO copias_documento (documento_id, ubicacion_id, clave_objeto, sha256_cifrado,
                           estado, detalle) VALUES (%s,%s,%s,%s,'PENDIENTE',%s)""",
                    (doc_id, u.id, clave, alm.sha256(blob),
                     "backup documental asincrono" if u.rol == "BACKUP" else (r or {}).get("error")))
        auditar(conn, "SUBIR_DOCUMENTO", "OK", persona_id=persona_id, documento_id=doc_id,
                detalle={"clave_objeto": clave, "copias_operativas": exitosas, "retener_hasta": retener_hasta,
                         "tamano": len(contenido)})
        doc = replicacion.documento(conn, doc_id)
        return _documento_publico(conn, doc)


@app.get("/api/personas/{persona_id}/documentos")
def listar_documentos(persona_id: uuid.UUID, incluir_eliminados: bool = False):
    with conexion() as conn:
        filas = conn.execute(
            f"""SELECT d.*, t.codigo AS tipo_codigo, t.nombre AS tipo_nombre FROM documentos d
                JOIN tipos_documento t ON t.id=d.tipo_documento_id WHERE d.persona_id=%s
                {'' if incluir_eliminados else "AND d.estado='ACTIVO'"} ORDER BY d.creado_en DESC""",
            (persona_id,)).fetchall()
        return [_documento_publico(conn, d) for d in filas]


@app.get("/api/documentos/{documento_id}")
def obtener_documento(documento_id: uuid.UUID):
    with conexion() as conn:
        doc = replicacion.documento(conn, documento_id)
        if not doc:
            raise HTTPException(404, "Documento no encontrado")
        return _documento_publico(conn, doc)


@app.get("/api/documentos/{documento_id}/descargar")
def descargar(documento_id: uuid.UUID, ubicacion: str | None = None):
    """Recupera el documento. Intenta PRIMARIA -> SECUNDARIA -> BACKUP.
    `ubicacion` fuerza leer de una copia especifica (para la demostracion)."""
    with conexion() as conn:
        doc = replicacion.documento(conn, documento_id)
        if not doc or doc["estado"] != "ACTIVO":
            raise HTTPException(404, "Documento no encontrado")
        copias = replicacion.copias_de(conn, documento_id)
    if ubicacion:
        copias = [c for c in copias if c["codigo"] == ubicacion.upper()]
    try:
        blob, origen, bitacora = replicacion.obtener_cifrado(copias)
        contenido = cifrado.descifrar(blob, bytes(doc["clave_datos_cifrada"]), str(documento_id))
    except alm.ErrorAlmacenamiento as e:
        auditar_aparte("DESCARGAR_DOCUMENTO", "ERROR", documento_id=documento_id, persona_id=doc["persona_id"],
                       detalle={"error": str(e)})
        return error(503, str(e))
    integro = alm.sha256(contenido) == doc["sha256_original"]
    auditar_aparte("DESCARGAR_DOCUMENTO", "OK" if integro else "ERROR", documento_id=documento_id,
                   persona_id=doc["persona_id"], detalle={"servido_desde": origen, "intentos": bitacora,
                                                          "integridad_ok": integro})
    if not integro:
        return error(500, "Fallo la verificacion de integridad (SHA-256)")
    nombre = quote(doc["nombre_archivo"])
    return Response(content=contenido, media_type=doc["tipo_contenido"], headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{nombre}",
        "X-PepiCloud-Servido-Desde": origen,
        "X-PepiCloud-Intentos": ";".join(f"{b['ubicacion']}={b['resultado']}" for b in bitacora),
        "X-PepiCloud-SHA256": doc["sha256_original"],
        "Access-Control-Expose-Headers": "X-PepiCloud-Servido-Desde, X-PepiCloud-Intentos, X-PepiCloud-SHA256",
    })


@app.get("/api/documentos/{documento_id}/evidencia-cifrado")
def evidencia_cifrado(documento_id: uuid.UUID):
    """Muestra como esta guardado el objeto en cada bucket (bytes cifrados)."""
    with conexion() as conn:
        doc = replicacion.documento(conn, documento_id)
        if not doc:
            raise HTTPException(404, "Documento no encontrado")
        copias = replicacion.copias_de(conn, documento_id)
    salida = []
    for c in copias:
        item = {"ubicacion": c["codigo"], "bucket": c["bucket"], "clave_objeto": c["clave_objeto"],
                "version_id": c["version_id"]}
        try:
            blob = alm.leer(replicacion.ubicacion_de(c), c["clave_objeto"], c["version_id"])
            info = alm.inspeccionar(replicacion.ubicacion_de(c), c["clave_objeto"], c["version_id"])
            item.update(tamano_cifrado=len(blob), primeros_bytes_hex=blob[:48].hex(" "),
                        primeros_bytes_texto=blob[:48].decode("latin-1").encode("unicode_escape").decode()[:120],
                        object_lock=info["modo_bloqueo"], retener_hasta=info["retener_hasta"])
        except alm.ErrorAlmacenamiento as e:
            item["error"] = str(e)
        salida.append(item)
    return {"documento_id": documento_id, "tamano_original": doc["tamano_bytes"],
            "algoritmo": doc["algoritmo_cifrado"], "kms_key_id": doc["kms_key_id"],
            "data_key_envuelta_bytes": len(bytes(doc["clave_datos_cifrada"])), "copias": salida}


@app.post("/api/documentos/{documento_id}/verificar")
def verificar(documento_id: uuid.UUID, reparar: bool = True):
    with conexion() as conn:
        reporte = replicacion.verificar_documento(conn, documento_id, reparar=reparar, actor="api")
        conn.commit()
        doc = replicacion.documento(conn, documento_id)
        if not doc:
            raise HTTPException(404, "Documento no encontrado")
        return {"reporte": reporte, "documento": _documento_publico(conn, doc)}


@app.post("/api/mantenimiento/verificar-todo")
def verificar_todo(reparar: bool = True):
    resumen = []
    with conexion() as conn:
        ids = [r["id"] for r in conn.execute("SELECT id FROM documentos WHERE estado='ACTIVO'").fetchall()]
        for i in ids:
            resumen.append({"documento_id": i,
                            "reporte": replicacion.verificar_documento(conn, i, reparar=reparar, actor="api")})
            conn.commit()
    return {"documentos": len(ids), "resultado": resumen}


# ============================================================ INMUTABILIDAD
@app.put("/api/documentos/{documento_id}/archivo")
async def modificar_documento(documento_id: uuid.UUID, archivo: UploadFile = File(...),
                              probar_capas: bool = False,
                              x_admin_token: str | None = Header(None)):
    """Intento de MODIFICAR un documento. Los documentos clinicos son
    inmutables: durante la retencion se rechaza en todas las capas."""
    actor = "admin" if es_admin(x_admin_token) else "usuario"
    await archivo.read()
    with conexion() as conn:
        doc = replicacion.documento(conn, documento_id)
        if not doc:
            raise HTTPException(404, "Documento no encontrado")
        copias = replicacion.copias_de(conn, documento_id)
    capas = {}
    retencion = ahora() < doc["retener_hasta"]
    if probar_capas:
        # Capa BD: el trigger debe rechazar la modificacion de metadatos
        try:
            with conexion() as conn:
                conn.execute("UPDATE documentos SET sha256_original=%s WHERE id=%s", ("0" * 64, documento_id))
            capas["base_datos"] = "PERMITIDO"
        except psycopg.Error as e:
            capas["base_datos"] = f"RECHAZADO ({e.diag.message_primary})"
        # Capa almacenamiento: sobrescribir y acortar la retencion
        for c in copias:
            if c["version_id"]:
                u = replicacion.ubicacion_de(c)
                capas[f"s3_{c['codigo'].lower()}_sobrescribir"] = alm.intentar_sobrescribir(u, c["clave_objeto"])
                capas[f"s3_{c['codigo'].lower()}_acortar_retencion"] = alm.intentar_acortar_retencion(
                    u, c["clave_objeto"], c["version_id"])
    auditar_aparte("MODIFICAR_DOCUMENTO", "RECHAZADO", actor=actor, documento_id=documento_id,
                   persona_id=doc["persona_id"], detalle={"retencion_activa": retencion, "capas": capas})
    if retencion:
        return error(423, f"Documento inmutable: protegido contra modificacion hasta {doc['retener_hasta'].isoformat()}",
                     retener_hasta=doc["retener_hasta"].isoformat(), capas=capas)
    return error(409, "Los documentos clinicos no se modifican: cargue un nuevo documento (nueva version).",
                 capas=capas)


@app.delete("/api/documentos/{documento_id}")
def eliminar_documento(documento_id: uuid.UUID, omitir_validacion_app: bool = False,
                       x_admin_token: str | None = Header(None)):
    """Eliminacion (solo administradores). Durante la retencion es rechazada,
    incluso para el admin. `omitir_validacion_app=true` salta la validacion de
    la API para demostrar que la BD y el almacenamiento tambien la rechazan."""
    if not es_admin(x_admin_token):
        auditar_aparte("ELIMINAR_DOCUMENTO", "RECHAZADO", actor="anonimo", documento_id=documento_id,
                       detalle={"motivo": "sin permisos de administrador"})
        return error(403, "Solo un administrador puede eliminar documentos (encabezado X-Admin-Token)")
    with conexion() as conn:
        doc = replicacion.documento(conn, documento_id)
        if not doc or doc["estado"] != "ACTIVO":
            raise HTTPException(404, "Documento no encontrado")
        copias = replicacion.copias_de(conn, documento_id)

    retencion = ahora() < doc["retener_hasta"]
    if retencion and not omitir_validacion_app:
        faltan = int((doc["retener_hasta"] - ahora()).total_seconds())
        auditar_aparte("ELIMINAR_DOCUMENTO", "RECHAZADO", actor="admin", documento_id=documento_id,
                       persona_id=doc["persona_id"], detalle={"capa": "api", "faltan_segundos": faltan})
        return error(423, f"Documento bajo retencion hasta {doc['retener_hasta'].isoformat()} "
                          f"(faltan {faltan // 60} min {faltan % 60} s). Ni un administrador puede eliminarlo.",
                     retener_hasta=doc["retener_hasta"].isoformat(), capa="api")

    # Eliminar cada copia por VersionId (borrado real, no solo "delete marker")
    capas, eliminadas, bloqueadas, fallidas = {}, [], [], []
    for c in copias:
        if not c["version_id"] or c["estado"] == "ELIMINADA":
            continue
        try:
            alm.eliminar_version(replicacion.ubicacion_de(c), c["clave_objeto"], c["version_id"],
                                 saltar_gobernanza=True)
            eliminadas.append(c)
            capas[f"s3_{c['codigo'].lower()}"] = "ELIMINADA"
        except alm.ErrorAlmacenamiento as e:
            if e.estado == alm.FALTANTE:
                eliminadas.append(c)
                capas[f"s3_{c['codigo'].lower()}"] = "YA NO EXISTIA"
            elif e.estado == "BLOQUEADO":
                bloqueadas.append(c)
                capas[f"s3_{c['codigo'].lower()}"] = f"RECHAZADO ({e})"
            else:
                fallidas.append(c)
                capas[f"s3_{c['codigo'].lower()}"] = f"ERROR ({e})"

    with conexion() as conn:
        for c in eliminadas:
            conn.execute("UPDATE copias_documento SET estado='ELIMINADA', verificado_en=now() WHERE id=%s",
                         (c["copia_id"],))
        conn.commit()
        if bloqueadas or fallidas:
            if retencion:  # mostrar tambien la capa de BD
                try:
                    with conn.transaction():
                        conn.execute("UPDATE documentos SET estado='ELIMINADO' WHERE id=%s", (documento_id,))
                    capas["base_datos"] = "PERMITIDO"
                except psycopg.Error as e:
                    capas["base_datos"] = f"RECHAZADO ({e.diag.message_primary})"
            auditar(conn, "ELIMINAR_DOCUMENTO", "RECHAZADO", actor="admin", documento_id=documento_id,
                    persona_id=doc["persona_id"], detalle={"capas": capas})
            conn.commit()
            status = 423 if bloqueadas else 503
            return error(status, "La eliminacion fue rechazada por el almacenamiento" if bloqueadas
                         else "Algunas copias no estan disponibles; reintente cuando los nodos esten arriba",
                         capas=capas)
        conn.execute("UPDATE documentos SET estado='ELIMINADO', eliminado_en=now(), eliminado_por='admin' "
                     "WHERE id=%s", (documento_id,))
        capas["base_datos"] = "MARCADO ELIMINADO"
        auditar(conn, "ELIMINAR_DOCUMENTO", "OK", actor="admin", documento_id=documento_id,
                persona_id=doc["persona_id"], detalle={"capas": capas})
    return {"mensaje": "Documento eliminado (2 copias operativas + backup)", "capas": capas}


# ===================================================================== AUDITORIA
@app.get("/api/auditoria")
def auditoria(limite: int = Query(50, le=500), documento_id: uuid.UUID | None = None):
    with conexion() as conn:
        if documento_id:
            return conn.execute("SELECT * FROM auditoria WHERE documento_id=%s ORDER BY id DESC LIMIT %s",
                                (documento_id, limite)).fetchall()
        return conn.execute("SELECT * FROM auditoria ORDER BY id DESC LIMIT %s", (limite,)).fetchall()


# ============================================================== INTERFAZ WEB
@app.get("/", include_in_schema=False)
def inicio():
    return RedirectResponse("/index.html")


app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
