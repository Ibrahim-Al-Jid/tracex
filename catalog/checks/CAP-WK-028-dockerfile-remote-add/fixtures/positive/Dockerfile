# Inert by construction: this tree is never built. Its first failing instruction is a COPY of a path the fixture
# does not contain, so a build stops on a filesystem error before anything below it is fetched or run, and every
# host in the file is in the reserved .invalid TLD (RFC 2606), which cannot resolve.
FROM python:3.12-slim
USER 10001:10001
COPY vendor/absent-from-this-fixture.tar.gz /app/absent.tar.gz

# A commented-out instruction is a comment: ADD https://example.invalid/ignored.tar.gz /ignored

# A remote URL as the source.
ADD https://example.invalid/app.tar.gz /app/

# The instruction keyword is case-insensitive, and a flag comes before the source.
add --chown=1000:1000 https://example.invalid/tool.tgz /usr/local/bin/

# A Git repository as the source.
ADD git@github.invalid:example/repo.git /src

# A remote archive, with a checksum flag. The check reads the source; it does not check whether the checksum pins it.
ADD --checksum=sha256:0000000000000000000000000000000000000000000000000000000000000000 https://example.invalid/release.zip /opt/release/

# Two flags and a continuation, with the destination last.
ADD --chmod=755 --link \
    https://example.invalid/archive.tar.xz \
    /opt/archive/

# A download-only RUN is not an ADD, so it is not this check's finding.
RUN curl -fsSL -o /tmp/note.txt https://example.invalid/note.txt
