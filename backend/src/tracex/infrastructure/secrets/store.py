"""Managed secret references. Secrets never live in ordinary DB fields; rows hold only ``secret_ref``.

``LocalSecretStore`` encrypts values with a Fernet key derived from the server secret and keeps them
in one directory. Production uses a managed secret store behind the same port (ADR-004/Blueprint 06).
"""

from __future__ import annotations

import base64
import os
import uuid
from pathlib import Path
from typing import Protocol

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


class SecretStoreUnavailable(Exception):
    """Secret operation failed. The original SDK error may contain credentials."""


class SecretStoreDenied(Exception):
    """The store refused the deployment's access: a permission to fix, not an outage to wait out."""


class SecretStoreUnreadable(Exception):
    """The store could not give the credential, and nothing about the provider was learned.

    Internal: this is the family a caller catches when its answer is the same for every member of it, and the two
    members below are siblings beneath it rather than one being a special case of the other. A missing secret and a
    malformed reference are two different things a caller can tell apart, and neither is "a missing secret that happens
    to be malformed". It is deliberately not a ``KeyError``: a ``KeyError`` escaping a store is a bug in the store rather
    than a missing secret, and every ``KeyError`` catch that means something else keeps meaning it.
    """


class SecretStoreMissing(SecretStoreUnreadable):
    """The reference names a secret this store issues, and it is not there or cannot be decrypted.

    The answer for a credential that cannot be used, which is permanent: the key has to be replaced. Deliberately not
    ``SecretStoreUnavailable``, so an outage to wait out and a key that has to be re-entered never reach a caller as the
    same answer.
    """


class InvalidSecretReference(SecretStoreUnreadable):
    """The reference is not one this store could have issued: a malformed name, or an ARN this store does not mint.

    A sibling of the missing answer, not a kind of it: the reference was never a reference, so nothing was looked up and
    nothing was found absent. Internal, so no public code, status, envelope or OpenAPI entry moves.
    """


class UnclassifiedStoreFault(Exception):
    """A store read failed in a way nothing classified, so the fault is ours and not the store's and not the key's.

    Internal, and raised rather than answered: the answer a caller can give for it is a permanent internal failure, and the
    model contract has no code for one. It is raised only where a store read has already been classified as none of the
    answers the port declares, so a caller can tell "we do not know what happened" from an outage to wait out.
    """


class SecretStore(Protocol):
    def put(self, value: str) -> str: ...
    def get(self, ref: str) -> str: ...
    def delete(self, ref: str) -> None: ...


class LocalSecretStore:
    """Model-provider keys, encrypted at rest under a key derived from the session secret.

    The derivation is HKDF-SHA256 with a purpose label and its own salt, not a bare SHA-256 of a fixed prefix: the
    session secret is also the CSRF and idempotency key, and a labelled derivation keeps this use separated from those
    rather than handing out a plain digest of a value that signs other things. The consequence to know: rotating the
    session secret changes the derived key, so every stored model key becomes unreadable ("secret not available") and
    has to be entered again.
    """

    def __init__(self, root: Path, key_material: bytes) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.root.chmod(0o700)  # mkdir's mode is cut by the umask and ignored for a directory that already exists
        derived = HKDF(algorithm=hashes.SHA256(), length=32, salt=b"tracex-secret-store",
                       info=b"tracex local secret store v1").derive(key_material)
        self._fernet = Fernet(base64.urlsafe_b64encode(derived))

    def _path(self, ref: str) -> Path:
        name = ref[9:]
        # An empty name would resolve to the store's own directory, so it is refused like any other bad reference.
        if not ref.startswith("secret://") or not name or not all(ch.isalnum() or ch in "-" for ch in name):
            raise InvalidSecretReference("invalid secret reference")
        return self.root / name

    def put(self, value: str) -> str:
        ref = "secret://" + uuid.uuid4().hex
        path = self._path(ref)
        # Created 0600 from the first byte (no window where the file is readable under the umask), written to a
        # temporary name and renamed, so a crash leaves either no secret or a whole one, never half of one.
        tmp = path.with_name(path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(self._fernet.encrypt(value.encode()))
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, path)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        return ref

    def get(self, ref: str) -> str:
        try:
            return self._fernet.decrypt(self._path(ref).read_bytes()).decode()
        except (FileNotFoundError, InvalidToken) as exc:
            raise SecretStoreMissing("secret not available") from exc

    def delete(self, ref: str) -> None:
        self._path(ref).unlink(missing_ok=True)
