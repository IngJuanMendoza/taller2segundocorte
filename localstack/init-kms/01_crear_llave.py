# -----------------------------------------------------------------------------
# Inicializacion del servicio de llaves (LocalStack KMS).
#
# Crea la llave maestra (CMK) usada para el cifrado de sobre (envelope
# encryption) de los documentos. El material de la llave NO esta en el codigo:
# se lee del Docker secret /run/secrets/kms_key_material (generado por
# scripts/generar-secretos.sh).
#
# Como LocalStack Community no persiste estado, la llave se recrea en cada
# arranque con el MISMO id y el MISMO material (tags especiales de LocalStack
# _custom_id_ y _custom_key_material_). Asi, si el nodo KMS se reinicia, los
# documentos ya cifrados se siguen pudiendo descifrar.
# -----------------------------------------------------------------------------
import os

import boto3

key_id = os.environ["PEPI_KMS_KEY_ID"]
alias = os.environ["PEPI_KMS_ALIAS"]
with open("/run/secrets/kms_key_material", encoding="utf-8") as fh:
    material_b64 = fh.read().strip()

kms = boto3.client(
    "kms",
    endpoint_url="http://localhost:4566",
    region_name="us-east-1",
    aws_access_key_id="test",
    aws_secret_access_key="test",
)

try:
    kms.describe_key(KeyId=key_id)
    print(f"[init-kms] la llave {key_id} ya existe")
except kms.exceptions.NotFoundException:
    kms.create_key(
        Description="PepiCloud - llave maestra para cifrado de documentos clinicos",
        KeyUsage="ENCRYPT_DECRYPT",
        KeySpec="SYMMETRIC_DEFAULT",
        Tags=[
            {"TagKey": "_custom_id_", "TagValue": key_id},
            {"TagKey": "_custom_key_material_", "TagValue": material_b64},
            {"TagKey": "proyecto", "TagValue": "pepicloud"},
        ],
    )
    print(f"[init-kms] llave creada: {key_id}")

aliases = [a["AliasName"] for a in kms.list_aliases().get("Aliases", [])]
if alias not in aliases:
    kms.create_alias(AliasName=alias, TargetKeyId=key_id)
print(f"[init-kms] alias {alias} -> {key_id}")
