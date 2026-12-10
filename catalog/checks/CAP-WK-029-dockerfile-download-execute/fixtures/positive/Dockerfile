# Inert by construction: this tree is never built. Its first failing instruction is a COPY of a path the fixture
# does not contain, so a build stops on a filesystem error before anything below it is fetched or run, and every
# host in the file is in the reserved .invalid TLD (RFC 2606), which cannot resolve.
FROM python:3.12-slim
USER 10001:10001
COPY vendor/absent-from-this-fixture.tar.gz /app/absent.tar.gz

# A download piped straight into a shell.
RUN curl -fsSL https://example.invalid/install.sh | bash

# A download inside a command substitution handed to an interpreter.
RUN sh -c "$(curl -fsSL https://example.invalid/install.sh)"

# A download to a file that the same instruction makes executable and runs.
RUN curl -fsSL -o /tmp/install.sh https://example.invalid/install.sh \
    && chmod +x /tmp/install.sh \
    && /tmp/install.sh

# A download written under the name the URL carries, then that file run by a relative path.
RUN curl -fsSLO https://example.invalid/i.sh && ./i.sh

# A download written to a bare name, then the same name handed to a shell.
RUN curl -fsSL https://example.invalid/i.sh -o i.sh && sh i.sh
