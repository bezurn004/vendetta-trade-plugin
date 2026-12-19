# Image for the ingest service and the API (docker-compose.yml picks the
# command: the default below runs ingest; the api service runs evo-api).
# Build context is the repository root (see docker-compose.yml).

# Stage 1: build the web UI (web/), so no Node install is needed on the PC.
FROM node:26-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

# Stage 2: the Python services. The api container serves the built UI at /.
FROM python:3.15-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app/backend
COPY backend/pyproject.toml ./
COPY backend/src ./src
RUN pip install ".[dev]"

COPY backend/alembic.ini ./
COPY backend/tests ./tests
COPY ruff.toml /app/
COPY db-batch/seed /app/db-batch/seed
COPY samples /app/samples
COPY tools /app/tools
COPY --from=web /web/dist /app/web/dist

ENV EVO_SEED_DIR=/app/db-batch/seed \
    EVO_WEB_DIR=/app/web/dist
EXPOSE 47700 8000
CMD ["sh", "-c", "alembic upgrade head && evo-seed && evo-ingest"]
