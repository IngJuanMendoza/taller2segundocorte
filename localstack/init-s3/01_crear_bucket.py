# -----------------------------------------------------------------------------
# Inicializacion de un nodo de almacenamiento de objetos (LocalStack S3).
# LocalStack ejecuta este script cada vez que el contenedor queda "ready".
#
# Crea el bucket con:
#   - Versionado (requisito de S3 Object Lock).
#   - Object Lock habilitado: cada objeto se escribe en modo COMPLIANCE con
#     una fecha "retain-until" (30 min). En COMPLIANCE nadie, ni siquiera el
#     usuario root / administrador, puede borrar la version ni acortar la
#     retencion antes de tiempo.
#   - Bloqueo de acceso publico.
#
# Nota: LocalStack Community no persiste el estado entre reinicios. Si el
# contenedor se recrea, el bucket se crea vacio: eso simula la PERDIDA TOTAL
# de una copia y el worker la reconstruye desde la otra copia o el backup.
# -----------------------------------------------------------------------------
import os

import boto3

bucket = os.environ["PEPI_BUCKET"]
s3 = boto3.client(
    "s3",
    endpoint_url="http://localhost:4566",
    region_name="us-east-1",
    aws_access_key_id="test",
    aws_secret_access_key="test",
)

existentes = [b["Name"] for b in s3.list_buckets().get("Buckets", [])]
if bucket not in existentes:
    s3.create_bucket(Bucket=bucket, ObjectLockEnabledForBucket=True)
    print(f"[init-s3] bucket creado: {bucket}")

s3.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})
s3.put_object_lock_configuration(
    Bucket=bucket,
    ObjectLockConfiguration={"ObjectLockEnabled": "Enabled"},
)
s3.put_public_access_block(
    Bucket=bucket,
    PublicAccessBlockConfiguration={
        "BlockPublicAcls": True,
        "IgnorePublicAcls": True,
        "BlockPublicPolicy": True,
        "RestrictPublicBuckets": True,
    },
)
print(f"[init-s3] bucket {bucket} listo (versionado + Object Lock)")
