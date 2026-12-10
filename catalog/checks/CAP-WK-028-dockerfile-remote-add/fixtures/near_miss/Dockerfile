# Inert by construction: this tree is never built. Its first failing instruction is a COPY of a path the fixture
# does not contain, so a build stops on a filesystem error before anything below it is fetched or run, and every
# host in the file is in the reserved .invalid TLD (RFC 2606), which cannot resolve.
# Every source here is local: an archive beside the Dockerfile, a tree in the build context, a flagged local file
# and a local file in a subdirectory. The RUN downloads a file and runs nothing, which is the other check's quiet
# shape.
FROM python:3.12-slim
USER 10001:10001
COPY vendor/absent-from-this-fixture.tar.gz /app/absent.tar.gz

ADD app.tar.gz /app/
ADD --chown=1000:1000 ./src /app/src
ADD --chmod=644 config.yaml /app/config.yaml
ADD vendor/tool.tgz /usr/local/bin/

RUN curl -fsSL -o /tmp/note.txt https://example.invalid/note.txt
