# Inert by construction: this tree is never built. Its first failing instruction is a COPY of a path the fixture
# does not contain, so a build stops on a filesystem error before anything below it is fetched or run, and every
# host in the file is in the reserved .invalid TLD (RFC 2606), which cannot resolve.
FROM python:3.12-slim
USER 10001:10001
COPY vendor/absent-from-this-fixture.tar.gz /app/absent.tar.gz

# Downloaded, verified against a pinned SHA-256, and only then made executable and run: the chain stops at the checksum
# unless the file is the one that was pinned.
RUN curl -fsSL -o /tmp/install.sh https://example.invalid/install.sh \
    && echo "9f2c0b7d4e6a1c3b5d8f0a2e4c6b8d1f3a5e7c9b0d2f4a6c8e1b3d5f7a9c0e2b  /tmp/install.sh" | sha256sum -c - \
    && chmod +x /tmp/install.sh \
    && /tmp/install.sh
