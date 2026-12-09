# Uma imagem base e dois alvos:
#   docker build --target api    -t notas-api .
#   docker build --target worker -t notas-worker .   (inclui Tesseract + português)
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY notas ./notas
COPY alembic ./alembic
COPY alembic.ini .
RUN useradd --create-home --uid 10001 appuser

FROM base AS api
USER appuser
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --start-period=20s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"
# As migrações rodam antes de subir a API (idempotente: alembic só aplica o que falta).
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn notas.api:app --host 0.0.0.0 --port 8000 --proxy-headers"]

FROM base AS worker
USER root
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-por \
 && rm -rf /var/lib/apt/lists/*
USER appuser
HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=5 CMD ["python", "-m", "notas.worker", "--healthcheck"]
CMD ["python", "-m", "notas.worker"]
