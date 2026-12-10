# Inert by construction: this tree is never built. Its first failing instruction is a COPY of a path the fixture
# does not contain, so a build stops on a filesystem error before anything below it is fetched or run. There is no
# remote source in the file at all: the archive is vendored into the build context and copied from it.
FROM python:3.12-slim
USER 10001:10001
COPY vendor/absent-from-this-fixture.tar.gz /app/absent.tar.gz

COPY vendor/app.tar.gz /app/
RUN tar -xzf /app/app.tar.gz -C /app

COPY vendor/tool.tgz /usr/local/bin/
COPY config.yaml /app/config.yaml
