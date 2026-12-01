# UNRUN: written for compose.yaml; no Docker daemon was available when this was authored.
FROM python:3.12-slim
WORKDIR /app
COPY backend/requirements.lock backend/pyproject.toml /app/backend/
COPY backend/src /app/backend/src
COPY backend/migrations /app/backend/migrations
COPY backend/alembic.ini /app/backend/alembic.ini
COPY configs /app/configs
COPY rules /app/rules
COPY policies /app/policies
COPY capabilities /app/capabilities
COPY tool-definitions /app/tool-definitions
RUN pip install --no-cache-dir -c backend/requirements.lock -e ./backend
RUN useradd --system --uid 10001 tracex
USER tracex
WORKDIR /app/backend
