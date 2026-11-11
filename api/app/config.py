"""Configuracion de PepiCloud.

Todos los valores sensibles se leen desde archivos montados como Docker
secrets (variables *_FILE). Nada sensible esta escrito en el codigo ni en la
imagen del contenedor.
"""
import os


def leer_secreto(var_archivo: str) -> str:
    ruta = os.environ.get(var_archivo)
    if not ruta:
        raise RuntimeError(f"Falta la variable {var_archivo} (ruta del secreto)")
    with open(ruta, encoding="utf-8") as fh:
        return fh.read().strip()


DB_HOST = os.environ.get("DB_HOST", "db")
DB_PORT = int(os.environ.get("DB_PORT", "5432"))
DB_NAME = os.environ.get("DB_NAME", "pepicloud")
DB_USER = os.environ.get("DB_USER", "pepicloud_app")

KMS_ENDPOINT = os.environ.get("KMS_ENDPOINT", "http://kms:4566")
KMS_KEY_ALIAS = os.environ.get("KMS_KEY_ALIAS", "alias/pepicloud-documentos")
KMS_PERFIL = os.environ.get("KMS_PERFIL", "kms")
REGION = os.environ.get("AWS_REGION", "us-east-1")

RETENCION_MINUTOS = float(os.environ.get("RETENCION_MINUTOS", "30"))
QUORUM_ESCRITURA = int(os.environ.get("QUORUM_ESCRITURA", "2"))
ESTRATEGIA_LECTURA = os.environ.get("ESTRATEGIA_LECTURA", "primaria-primero")  # o "round-robin"
MAX_TAMANO_BYTES = int(float(os.environ.get("MAX_TAMANO_MB", "20")) * 1024 * 1024)

WORKER_INTERVALO_SEG = float(os.environ.get("WORKER_INTERVALO_SEG", "10"))
VERIFICACION_INTERVALO_SEG = float(os.environ.get("VERIFICACION_INTERVALO_SEG", "30"))
AUTO_REPARAR = os.environ.get("AUTO_REPARAR", "true").lower() == "true"


def db_password() -> str:
    return leer_secreto("DB_PASSWORD_FILE")


def admin_token() -> str:
    return leer_secreto("ADMIN_TOKEN_FILE")
