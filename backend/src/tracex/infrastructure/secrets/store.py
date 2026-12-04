"""Managed secret references. Secrets never live in ordinary DB fields; rows hold only ``secret_ref``.

``LocalSecretStore`` encrypts values with a Fernet key derived from the server secret and keeps them
in one directory. Production uses a managed secret store behind the same port (ADR-004/Blueprint 06).
"""

from __future__ import annotations

import base64
import hashlib
import os
import uuid
from pathlib import Path
from typing import Protocol

from cryptography.fernet import Fernet, InvalidToken


class SecretStoreUnavailable(Exception):
    """Secret operation failed. The original SDK error may contain credentials."""


class SecretStoreDenied(Exception):
    """The store refused the deployment's access: a permission to fix, not an outage to wait out."""


class SecretStore(Protocol):
    def put(self, value: str) -> str: ...
    def get(self, ref: str) -> str: ...
    def delete(self, ref: str) -> None: ...


class LocalSecretStore:
    def __init__(self, root: Path, key_material: bytes) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.root.chmod(0o700)  # mkdir's mode is cut by the umask and ignored for a directory that already exists
        self._fernet = Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"tracex-secret-store" + key_material).digest()))

    def _path(self, ref: str) -> Path:
        name = ref[9:]
        # An empty name would resolve to the store's own directory, so it is refused like any other bad reference.
        if not ref.startswith("secret://") or not name or not all(ch.isalnum() or ch in "-" for ch in name):
            raise KeyError("invalid secret reference")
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
            raise KeyError("secret not available") from exc

    def delete(self, ref: str) -> None:
        self._path(ref).unlink(missing_ok=True)
