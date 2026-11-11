"""Cifrado en reposo con cifrado de sobre (envelope encryption).

1. Por cada documento se pide a KMS una llave de datos (data key) AES-256.
2. El archivo se cifra con AES-256-GCM usando esa llave (autenticado: detecta
   cualquier alteracion). El id del documento va como dato asociado (AAD).
3. Se guarda SOLO la data key envuelta (cifrada por la llave maestra de KMS);
   la data key en claro se descarta de memoria.
4. Para leer, se pide a KMS que desenvuelva la data key y se descifra.

Lo que queda en los buckets es: b"PEPI1" + nonce(12) + texto_cifrado+tag.
"""
import os
from functools import lru_cache

import boto3
from botocore.config import Config
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import config

CABECERA = b"PEPI1"


@lru_cache(maxsize=1)
def _kms():
    sesion = boto3.session.Session(profile_name=config.KMS_PERFIL)
    return sesion.client(
        "kms", endpoint_url=config.KMS_ENDPOINT, region_name=config.REGION,
        config=Config(connect_timeout=3, read_timeout=5, retries={"max_attempts": 2}),
    )


def cifrar(contenido: bytes, documento_id: str) -> tuple[bytes, bytes, str]:
    """Devuelve (blob_cifrado, data_key_envuelta, arn_llave_maestra)."""
    contexto = {"documento_id": documento_id}
    dk = _kms().generate_data_key(KeyId=config.KMS_KEY_ALIAS, KeySpec="AES_256",
                                  EncryptionContext=contexto)
    nonce = os.urandom(12)
    texto_cifrado = AESGCM(dk["Plaintext"]).encrypt(nonce, contenido, documento_id.encode())
    return CABECERA + nonce + texto_cifrado, dk["CiphertextBlob"], dk["KeyId"]


def descifrar(blob: bytes, data_key_envuelta: bytes, documento_id: str) -> bytes:
    if not blob.startswith(CABECERA):
        raise ValueError("Formato de objeto cifrado desconocido")
    r = _kms().decrypt(CiphertextBlob=data_key_envuelta,
                       EncryptionContext={"documento_id": documento_id})
    nonce = blob[len(CABECERA):len(CABECERA) + 12]
    return AESGCM(r["Plaintext"]).decrypt(nonce, blob[len(CABECERA) + 12:], documento_id.encode())


def kms_disponible() -> bool:
    try:
        _kms().describe_key(KeyId=config.KMS_KEY_ALIAS)
        return True
    except Exception:  # noqa: BLE001
        return False
