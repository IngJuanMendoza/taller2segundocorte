"""worker-backup: proceso INDEPENDIENTE de la API.

Bucle:
  1. Backup documental: copia a s3-backup los documentos nuevos (asincrono,
     no bloquea la carga; el backup no es una tercera copia activa).
  2. Verificacion periodica de todas las copias (HEAD por VersionId) y, si
     AUTO_REPARAR=true, reconstruccion automatica de copias perdidas desde
     otra copia sana (sin volver a cargar el archivo original).
"""
import logging
import time

from . import config, replicacion
from .db import conexion

logging.basicConfig(level=logging.INFO, format="%(asctime)s [worker-backup] %(message)s")
log = logging.getLogger("worker")


def ciclo_backup():
    with conexion() as conn:
        n = replicacion.respaldar_pendientes(conn)
    if n:
        log.info("backup documental: %s documento(s) respaldado(s) en s3-backup", n)


def ciclo_verificacion():
    with conexion() as conn:
        ids = [r["id"] for r in conn.execute("SELECT id FROM documentos WHERE estado='ACTIVO'").fetchall()]
        problemas = 0
        for i in ids:
            reporte = replicacion.verificar_documento(conn, i, reparar=config.AUTO_REPARAR, actor="worker-backup")
            conn.commit()
            for r in reporte:
                if r["estado"] != "DISPONIBLE":
                    problemas += 1
                    log.info("documento %s copia %s -> %s %s", i, r["ubicacion"], r["estado"],
                             r.get("origen") or r.get("detalle") or "")
    log.info("verificacion: %s documento(s) revisados, %s novedad(es)", len(ids), problemas)


def main():
    log.info("iniciado (intervalo backup=%ss, verificacion=%ss, auto_reparar=%s)",
             config.WORKER_INTERVALO_SEG, config.VERIFICACION_INTERVALO_SEG, config.AUTO_REPARAR)
    ultima_verificacion = 0.0
    while True:
        try:
            ciclo_backup()
            if time.monotonic() - ultima_verificacion >= config.VERIFICACION_INTERVALO_SEG:
                ciclo_verificacion()
                ultima_verificacion = time.monotonic()
        except Exception as exc:  # noqa: BLE001
            log.warning("error en el ciclo: %s", exc)
        time.sleep(config.WORKER_INTERVALO_SEG)


if __name__ == "__main__":
    main()
