"""Verificacion, reparacion (auto-recuperacion) y backup documental.

Lo usan tanto la API (boton "Verificar / reparar") como el worker-backup,
que corre como proceso independiente.
"""
from __future__ import annotations

import base64
from datetime import datetime, timezone

from . import almacenamiento as alm
from .db import auditar

SQL_COPIAS = """
SELECT c.id AS copia_id, c.documento_id, c.clave_objeto, c.version_id, c.etag, c.sha256_cifrado,
       c.estado, c.almacenado_en, c.verificado_en, c.detalle,
       u.id AS ubicacion_id, u.codigo, u.rol, u.endpoint_url, u.bucket, u.region,
       u.perfil_credenciales, u.prioridad_lectura
FROM copias_documento c JOIN ubicaciones_almacenamiento u ON u.id = c.ubicacion_id
WHERE c.documento_id = %s ORDER BY u.prioridad_lectura
"""


def ubicacion_de(fila: dict) -> alm.Ubicacion:
    return alm.Ubicacion(fila["ubicacion_id"], fila["codigo"], fila["rol"], fila["endpoint_url"],
                         fila["bucket"], fila["region"], fila["perfil_credenciales"],
                         fila["prioridad_lectura"])


def copias_de(conn, documento_id) -> list[dict]:
    return conn.execute(SQL_COPIAS, (documento_id,)).fetchall()


def metadatos_objeto(doc: dict) -> dict[str, str]:
    """Metadatos que viajan con el objeto: permiten reconstruir la relacion
    objeto -> documento -> persona incluso sin la base de datos."""
    return {
        "documento-id": str(doc["id"]),
        "persona-id": str(doc["persona_id"]),
        "tipo-documento": str(doc["tipo_codigo"]),
        "sha256-original": doc["sha256_original"],
        "kms-key-id": doc["kms_key_id"],
        "data-key-envuelta": base64.b64encode(bytes(doc["clave_datos_cifrada"])).decode(),
        "algoritmo": doc["algoritmo_cifrado"],
    }


def documento(conn, documento_id) -> dict | None:
    return conn.execute(
        """SELECT d.*, t.codigo AS tipo_codigo, t.nombre AS tipo_nombre
           FROM documentos d JOIN tipos_documento t ON t.id = d.tipo_documento_id
           WHERE d.id = %s""", (documento_id,)).fetchone()


def obtener_cifrado(copias: list[dict], excluir: set[str] | None = None) -> tuple[bytes, str, list]:
    """Lee el objeto cifrado de la primera copia sana (en orden de lectura).
    Verifica el SHA-256 del contenido cifrado (detecta corrupcion)."""
    bitacora = []
    for c in alm.orden_lectura(copias):
        if excluir and c["codigo"] in excluir:
            continue
        if not c["version_id"]:
            bitacora.append({"ubicacion": c["codigo"], "resultado": "SIN_COPIA", "detalle": c["estado"]})
            continue
        try:
            blob = alm.leer(ubicacion_de(c), c["clave_objeto"], c["version_id"])
        except alm.ErrorAlmacenamiento as e:
            bitacora.append({"ubicacion": c["codigo"], "resultado": e.estado, "detalle": str(e)})
            continue
        if c["sha256_cifrado"] and alm.sha256(blob) != c["sha256_cifrado"]:
            bitacora.append({"ubicacion": c["codigo"], "resultado": "CORRUPTA",
                             "detalle": "el SHA-256 no coincide"})
            continue
        bitacora.append({"ubicacion": c["codigo"], "resultado": "OK"})
        return blob, c["codigo"], bitacora
    raise alm.ErrorAlmacenamiento(alm.NO_DISPONIBLE,
                                  "Ninguna copia (operativa ni backup) esta disponible")


def _actualizar_copia(conn, copia_id, estado, detalle=None, **campos):
    sets = ["estado = %s", "verificado_en = now()", "detalle = %s"]
    vals = [estado, detalle]
    for k, v in campos.items():
        sets.append(f"{k} = %s")
        vals.append(v)
    vals.append(copia_id)
    conn.execute(f"UPDATE copias_documento SET {', '.join(sets)} WHERE id = %s", vals)


def _escribir_copia(conn, doc, copia, blob, origen, actor, accion):
    u = ubicacion_de(copia)
    res = alm.escribir(u, copia["clave_objeto"], blob, doc["retener_hasta"], metadatos_objeto(doc))
    _actualizar_copia(conn, copia["copia_id"], alm.DISPONIBLE, f"{accion} desde {origen}",
                      version_id=res["version_id"], etag=res["etag"],
                      sha256_cifrado=res["sha256_cifrado"], almacenado_en=datetime.now(timezone.utc))
    auditar(conn, accion, "OK", actor=actor, documento_id=doc["id"], persona_id=doc["persona_id"],
            detalle={"ubicacion": copia["codigo"], "origen": origen, "version_id": res["version_id"]})
    return res


def verificar_documento(conn, documento_id, *, reparar: bool, actor: str) -> list[dict]:
    """Revisa cada copia (HEAD por version). Si falta y `reparar`, la reconstruye
    desde otra copia sana sin volver a cargar el archivo original."""
    doc = documento(conn, documento_id)
    if not doc or doc["estado"] != "ACTIVO":
        return []
    copias = copias_de(conn, documento_id)
    reporte = []
    for c in copias:
        u = ubicacion_de(c)
        estado, detalle = alm.DISPONIBLE, None
        if not c["version_id"]:
            estado, detalle = (c["estado"] if c["estado"] == "PENDIENTE" else alm.FALTANTE), "sin version registrada"
        else:
            try:
                alm.inspeccionar(u, c["clave_objeto"], c["version_id"])
            except alm.ErrorAlmacenamiento as e:
                estado, detalle = e.estado, str(e)
        if estado == alm.DISPONIBLE:
            _actualizar_copia(conn, c["copia_id"], alm.DISPONIBLE, c["detalle"])
            reporte.append({"ubicacion": c["codigo"], "estado": "DISPONIBLE"})
            continue
        if estado in (alm.FALTANTE, "PENDIENTE") and reparar:
            try:
                blob, origen, _ = obtener_cifrado(copias, excluir={c["codigo"]})
                accion = "BACKUP_DOCUMENTAL" if c["rol"] == "BACKUP" and not c["version_id"] else "REPARACION_COPIA"
                _escribir_copia(conn, doc, c, blob, origen, actor, accion)
                reporte.append({"ubicacion": c["codigo"], "estado": "REPARADA", "origen": origen})
                continue
            except alm.ErrorAlmacenamiento as e:
                detalle = f"{detalle} | reparacion fallida: {e}"
        nuevo = estado if estado in (alm.FALTANTE, alm.NO_DISPONIBLE, "PENDIENTE") else alm.ERROR
        _actualizar_copia(conn, c["copia_id"], nuevo, detalle)
        reporte.append({"ubicacion": c["codigo"], "estado": nuevo, "detalle": detalle})
    return reporte


def respaldar_pendientes(conn, actor="worker-backup", limite=20) -> int:
    """Backup documental asincrono: copia a la ubicacion BACKUP los documentos
    cuya copia de backup esta PENDIENTE o FALTANTE."""
    filas = conn.execute(
        """SELECT c.documento_id FROM copias_documento c
           JOIN ubicaciones_almacenamiento u ON u.id = c.ubicacion_id
           JOIN documentos d ON d.id = c.documento_id
           WHERE u.rol = 'BACKUP' AND c.estado IN ('PENDIENTE','FALTANTE') AND d.estado = 'ACTIVO'
           ORDER BY d.creado_en LIMIT %s""", (limite,)).fetchall()
    hechos = 0
    for f in filas:
        doc = documento(conn, f["documento_id"])
        copias = copias_de(conn, f["documento_id"])
        bk = next(c for c in copias if c["rol"] == "BACKUP")
        try:
            blob, origen, _ = obtener_cifrado(copias, excluir={bk["codigo"]})
            _escribir_copia(conn, doc, bk, blob, origen, actor, "BACKUP_DOCUMENTAL")
            hechos += 1
        except alm.ErrorAlmacenamiento as e:
            _actualizar_copia(conn, bk["copia_id"], bk["estado"], f"backup pendiente: {e}")
        conn.commit()
    return hechos
