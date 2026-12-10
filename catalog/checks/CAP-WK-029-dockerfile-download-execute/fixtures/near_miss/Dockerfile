# Inert by construction: this tree is never built. Its first failing instruction is a COPY of a path the fixture
# does not contain, so a build stops on a filesystem error before anything below it is fetched or run, and every
# host in the file is in the reserved .invalid TLD (RFC 2606), which cannot resolve.
FROM python:3.12-slim
USER 10001:10001
COPY vendor/absent-from-this-fixture.tar.gz /app/absent.tar.gz

# Downloaded to a file, and nothing in this instruction runs it.
RUN curl -fsSL -o /tmp/app.tar.gz https://example.invalid/app.tar.gz

# Piped into an extractor, which unpacks an archive and runs nothing.
RUN curl -fsSL https://example.invalid/app.tar.gz | tar -xz -C /opt

# Piped into a checksum verification.
RUN curl -fsSL https://example.invalid/app.tar.gz | sha256sum -c -

# A wget file target, downloaded only.
RUN wget -q -O /tmp/note.txt https://example.invalid/note.txt
