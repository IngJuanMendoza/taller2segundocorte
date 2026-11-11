FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Solo el codigo y la interfaz web. NINGUN secreto entra a la imagen
# (ver .dockerignore): las credenciales llegan en tiempo de ejecucion
# como Docker secrets montados en /run/secrets.
COPY app ./app
COPY static ./static

RUN useradd --system --uid 10001 pepi
USER pepi
EXPOSE 8000
