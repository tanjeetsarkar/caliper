# One image: the API serves the built web app, so there is a single container to run.

FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    STATIC_DIR=/opt/caliper/static \
    SEMANTIC_DIR=/opt/caliper/semantic_models \
    SEMANTIC_REPO_CACHE=/data/semantic-repo.git \
    DUCKDB_PATH=/data/local_warehouse.duckdb
# git is required: Caliper reads metric definitions from a Git repository.
RUN apt-get update \
    && apt-get install -y --no-install-recommends git openssh-client ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 caliper \
    && mkdir -p /data && chown caliper /data
WORKDIR /opt/caliper/backend
COPY backend/pyproject.toml ./
COPY backend/app ./app
COPY backend/alembic.ini ./
COPY backend/alembic ./alembic
RUN pip install .
COPY semantic_models /opt/caliper/semantic_models
COPY --from=web /web/dist /opt/caliper/static
COPY deploy/entrypoint.sh /usr/local/bin/caliper-entrypoint
USER caliper
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz')"
ENTRYPOINT ["caliper-entrypoint"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
