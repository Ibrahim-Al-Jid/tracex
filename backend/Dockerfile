# API and migration image. The `docker` CI job builds it and runs the stack on every pull request; see docs/foundation/docker.md.
FROM python:3.12-slim
WORKDIR /app
COPY backend/requirements.lock backend/pyproject.toml /app/backend/
COPY backend/src /app/backend/src
COPY backend/migrations /app/backend/migrations
COPY backend/alembic.ini /app/backend/alembic.ini
COPY configs /app/configs
COPY engine /app/engine
COPY rules /app/rules
COPY capabilities /app/capabilities
COPY tool-definitions /app/tool-definitions
# The lock is the full closure and every pin carries the sha256 of every file PyPI publishes, so it is installed
# as requirements with hash checking on; the project itself then goes in without dependencies, because they are
# already there and pip cannot hash-check an editable local path. The `docker` CI job builds this image.
RUN pip install --no-cache-dir --require-hashes -r backend/requirements.lock
RUN pip install --no-cache-dir --no-deps -e ./backend
RUN useradd --system --uid 10001 --create-home tracex && mkdir -p /data && chown tracex /data
USER tracex
WORKDIR /app/backend
