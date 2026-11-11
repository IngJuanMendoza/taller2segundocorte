Esta carpeta contiene las credenciales y llaves de PepiCloud.
Se generan con `bash scripts/generar-secretos.sh` y NO se versionan ni se copian a las imagenes.
Docker Compose las monta en los contenedores como Docker secrets (/run/secrets/<nombre>).
