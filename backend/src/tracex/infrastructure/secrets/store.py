"""Managed secret references. Secrets never live in ordinary DB fields; rows hold only ``secret_ref``.

``LocalSecretStore`` encrypts values with a Fernet key derived from the server secret and keeps them
in one directory. Production uses a managed secret store behind the same port (ADR-004/Blueprint 06).
"""

from __future__ import annotations

import base64
import hashlib
import uuid
from pathlib import Path
from typing import Protocol

from cryptography.fernet import Fernet, InvalidToken


class SecretStoreUnavailable(Exception):
    """Secret operation failed. The original SDK error may contain credentials."""


class SecretStore(Protocol):
    def put(self, value: str) -> str: ...
    def get(self, ref: str) -> str: ...
    def delete(self, ref: str) -> None: ...


class LocalSecretStore:
    def __init__(self, root: Path, key_material: bytes) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._fernet = Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"tracex-secret-store" + key_material).digest()))

    def _path(self, ref: str) -> Path:
        if not ref.startswith("secret://") or not all(ch.isalnum() or ch in "-" for ch in ref[9:]):
            raise KeyError("invalid secret reference")
        return self.root / ref[9:]

    def put(self, value: str) -> str:
        ref = "secret://" + uuid.uuid4().hex
        path = self._path(ref)
        path.write_bytes(self._fernet.encrypt(value.encode()))
        path.chmod(0o600)
        return ref

    def get(self, ref: str) -> str:
        try:
            return self._fernet.decrypt(self._path(ref).read_bytes()).decode()
        except (FileNotFoundError, InvalidToken) as exc:
            raise KeyError("secret not available") from exc

    def delete(self, ref: str) -> None:
        self._path(ref).unlink(missing_ok=True)
