"""Capa de almacenamiento de objetos (S3 en LocalStack).

- Las ubicaciones (nodos) se leen de la tabla ubicaciones_almacenamiento.
- Escritura activo-activo: el objeto cifrado se escribe EN PARALELO en todas
  las ubicaciones OPERATIVAS (PRIMARIA y SECUNDARIA).
- Cada objeto se escribe con S3 Object Lock en modo COMPLIANCE hasta
  retener_hasta, y con If-None-Match:* (no se puede sobrescribir la llave).
- Lectura con conmutacion por falla (failover): PRIMARIA -> SECUNDARIA -> BACKUP.
"""
from __future__ import annotations

import hashlib
import itertools
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from . import config

# Estados de una copia
DISPONIBLE, FALTANTE, NO_DISPONIBLE, ERROR = "DISPONIBLE", "FALTANTE", "NO_DISPONIBLE", "ERROR"

_CODIGOS_FALTANTE = {"404", "NoSuchKey", "NoSuchVersion", "NoSuchBucket", "NotFound"}
_rr = itertools.count()


@dataclass(frozen=True)
class Ubicacion:
    id: int
    codigo: str
    rol: str
    endpoint_url: str
    bucket: str
    region: str
    perfil_credenciales: str
    prioridad_lectura: int


def cargar_ubicaciones(conn) -> list[Ubicacion]:
    filas = conn.execute(
        """SELECT id, codigo, rol, endpoint_url, bucket, region, perfil_credenciales, prioridad_lectura
           FROM ubicaciones_almacenamiento WHERE activa ORDER BY prioridad_lectura"""
    ).fetchall()
    return [Ubicacion(**f) for f in filas]


@lru_cache(maxsize=16)
def cliente(endpoint_url: str, perfil: str, region: str):
    sesion = boto3.session.Session(profile_name=perfil)
    return sesion.client(
        "s3", endpoint_url=endpoint_url, region_name=region,
        config=Config(
            connect_timeout=2, read_timeout=4,            # deteccion rapida de nodo caido
            retries={"max_attempts": 1, "mode": "standard"},
            s3={"addressing_style": "path"},
        ),
    )


def _c(u: Ubicacion):
    return cliente(u.endpoint_url, u.perfil_credenciales, u.region)


class ErrorAlmacenamiento(Exception):
    def __init__(self, estado: str, mensaje: str, codigo: str | None = None):
        super().__init__(mensaje)
        self.estado = estado          # FALTANTE | NO_DISPONIBLE | BLOQUEADO | ERROR
        self.codigo = codigo


def _traducir(exc: Exception) -> ErrorAlmacenamiento:
    if isinstance(exc, ClientError):
        codigo = exc.response.get("Error", {}).get("Code", "")
        msg = exc.response.get("Error", {}).get("Message", str(exc))
        if codigo in _CODIGOS_FALTANTE:
            return ErrorAlmacenamiento(FALTANTE, f"{codigo}: {msg}", codigo)
        if codigo in ("AccessDenied",):
            return ErrorAlmacenamiento("BLOQUEADO", f"{codigo}: {msg}", codigo)
        if codigo in ("PreconditionFailed",):
            return ErrorAlmacenamiento("BLOQUEADO", f"{codigo}: {msg}", codigo)
        return ErrorAlmacenamiento(ERROR, f"{codigo}: {msg}", codigo)
    if isinstance(exc, BotoCoreError):
        return ErrorAlmacenamiento(NO_DISPONIBLE, f"{type(exc).__name__}: {exc}", type(exc).__name__)
    return ErrorAlmacenamiento(ERROR, str(exc))


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ------------------------------------------------------------------ operaciones
def escribir(u: Ubicacion, clave: str, blob: bytes, retener_hasta: datetime,
             metadatos: dict[str, str]) -> dict:
    """Escribe un objeto inmutable. Devuelve version_id, etag y sha256 del cifrado."""
    params = dict(Bucket=u.bucket, Key=clave, Body=blob, ContentType="application/octet-stream",
                  Metadata=metadatos, IfNoneMatch="*")
    if retener_hasta > datetime.now(timezone.utc):
        params.update(ObjectLockMode="COMPLIANCE", ObjectLockRetainUntilDate=retener_hasta)
    try:
        r = _c(u).put_object(**params)
    except Exception as exc:  # noqa: BLE001
        raise _traducir(exc) from exc
    return {"version_id": r.get("VersionId"), "etag": (r.get("ETag") or "").strip('"'),
            "sha256_cifrado": sha256(blob)}


def escribir_en_paralelo(ubicaciones: list[Ubicacion], clave: str, blob: bytes,
                         retener_hasta: datetime, metadatos: dict[str, str]) -> dict:
    """Escritura activo-activo: todas las ubicaciones al mismo tiempo."""
    resultados: dict[str, dict] = {}

    def tarea(u: Ubicacion):
        try:
            return u, {"ok": True, **escribir(u, clave, blob, retener_hasta, metadatos)}
        except ErrorAlmacenamiento as e:
            return u, {"ok": False, "estado": e.estado, "error": str(e)}

    with ThreadPoolExecutor(max_workers=len(ubicaciones) or 1) as ex:
        for u, res in ex.map(tarea, ubicaciones):
            resultados[u.codigo] = res
    return resultados


def leer(u: Ubicacion, clave: str, version_id: str | None) -> bytes:
    kw = dict(Bucket=u.bucket, Key=clave)
    if version_id:
        kw["VersionId"] = version_id
    try:
        return _c(u).get_object(**kw)["Body"].read()
    except Exception as exc:  # noqa: BLE001
        raise _traducir(exc) from exc


def inspeccionar(u: Ubicacion, clave: str, version_id: str | None) -> dict:
    kw = dict(Bucket=u.bucket, Key=clave)
    if version_id:
        kw["VersionId"] = version_id
    try:
        r = _c(u).head_object(**kw)
    except Exception as exc:  # noqa: BLE001
        raise _traducir(exc) from exc
    return {"tamano": r.get("ContentLength"), "modo_bloqueo": r.get("ObjectLockMode"),
            "retener_hasta": r.get("ObjectLockRetainUntilDate"), "version_id": r.get("VersionId")}


def eliminar_version(u: Ubicacion, clave: str, version_id: str, *, saltar_gobernanza=False) -> None:
    kw = dict(Bucket=u.bucket, Key=clave, VersionId=version_id)
    if saltar_gobernanza:
        kw["BypassGovernanceRetention"] = True     # en COMPLIANCE igual es rechazado
    try:
        _c(u).delete_object(**kw)
    except Exception as exc:  # noqa: BLE001
        raise _traducir(exc) from exc


def intentar_sobrescribir(u: Ubicacion, clave: str) -> str:
    """Intenta reemplazar el objeto (debe fallar por If-None-Match/Object Lock)."""
    try:
        _c(u).put_object(Bucket=u.bucket, Key=clave, Body=b"contenido alterado", IfNoneMatch="*")
        return "PERMITIDO"
    except Exception as exc:  # noqa: BLE001
        return f"RECHAZADO ({_traducir(exc)})"


def intentar_acortar_retencion(u: Ubicacion, clave: str, version_id: str) -> str:
    try:
        _c(u).put_object_retention(
            Bucket=u.bucket, Key=clave, VersionId=version_id,
            Retention={"Mode": "COMPLIANCE",
                       "RetainUntilDate": datetime.now(timezone.utc) + timedelta(seconds=5)},
            BypassGovernanceRetention=True)
        return "PERMITIDO"
    except Exception as exc:  # noqa: BLE001
        return f"RECHAZADO ({_traducir(exc)})"


def salud(u: Ubicacion) -> dict:
    try:
        _c(u).head_bucket(Bucket=u.bucket)
        return {"estado": "ARRIBA"}
    except Exception as exc:  # noqa: BLE001
        e = _traducir(exc)
        return {"estado": "ABAJO" if e.estado == NO_DISPONIBLE else "SIN_BUCKET", "detalle": str(e)}


def orden_lectura(copias: list[dict]) -> list[dict]:
    """Ordena las copias para leer: operativas primero, backup al final."""
    operativas = [c for c in copias if c["rol"] == "OPERATIVA"]
    backup = [c for c in copias if c["rol"] == "BACKUP"]
    operativas.sort(key=lambda c: c["prioridad_lectura"])
    if config.ESTRATEGIA_LECTURA == "round-robin" and operativas:
        k = next(_rr) % len(operativas)
        operativas = operativas[k:] + operativas[:k]
    return operativas + backup
