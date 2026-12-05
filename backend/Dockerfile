# API and migration image. The `docker` CI job builds it and runs the stack on every pull request; see docs/foundation/docker.md.
FROM python:3.12-slim
WORKDIR /app
COPY backend/requirements.lock backend/pyproject.toml /app/backend/
COPY backend/src /app/backend/src
COPY backend/migrations /app/backend/migrations
COPY backend/alembic.ini /app/backend/alembic.ini
COPY configs /app/configs
COPY rules /app/rules
COPY capabilities /app/capabilities
COPY tool-definitions /app/tool-definitions
RUN pip install --no-cache-dir -c backend/requirements.lock -e ./backend
RUN useradd --system --uid 10001 --create-home tracex && mkdir -p /data && chown tracex /data
USER tracex
WORKDIR /app/backend
