"""F5: the local secret store creates files private from the first byte and never leaves a partial secret."""

from __future__ import annotations

import base64
import hashlib
import os
import stat
from pathlib import Path

import pytest

from tracex.infrastructure.secrets.store import InvalidSecretReference, LocalSecretStore, SecretStoreMissing

KEY = b"k" * 40


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_a_secret_file_is_private_even_under_a_permissive_umask(tmp_path: Path) -> None:
    old = os.umask(0o000)
    try:
        store = LocalSecretStore(tmp_path / "s", KEY)
        ref = store.put("sk-test-secret-value")
    finally:
        os.umask(old)
    assert mode(tmp_path / "s" / ref[9:]) == 0o600
    assert mode(tmp_path / "s") == 0o700


def test_an_existing_loose_directory_is_tightened(tmp_path: Path) -> None:
    d = tmp_path / "s"
    d.mkdir(mode=0o755)
    d.chmod(0o755)
    LocalSecretStore(d, KEY)
    assert mode(d) == 0o700


def test_round_trip_and_delete(tmp_path: Path) -> None:
    store = LocalSecretStore(tmp_path / "s", KEY)
    ref = store.put("value-1")
    assert store.get(ref) == "value-1"
    store.delete(ref)
    with pytest.raises(SecretStoreMissing):
        store.get(ref)
    store.delete(ref)  # deleting twice is not an error


def test_the_stored_bytes_are_not_the_plaintext(tmp_path: Path) -> None:
    store = LocalSecretStore(tmp_path / "s", KEY)
    ref = store.put("plain-text-needle")
    assert b"plain-text-needle" not in (tmp_path / "s" / ref[9:]).read_bytes()


def test_a_failed_write_leaves_neither_a_secret_nor_a_temporary_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = LocalSecretStore(tmp_path / "s", KEY)

    def boom(*_a: object, **_k: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        store.put("value")
    assert list((tmp_path / "s").iterdir()) == []


def test_a_different_server_key_cannot_read_the_secret(tmp_path: Path) -> None:
    ref = LocalSecretStore(tmp_path / "s", KEY).put("value")
    with pytest.raises(SecretStoreMissing):
        LocalSecretStore(tmp_path / "s", b"z" * 40).get(ref)


@pytest.mark.parametrize("ref", ["secret://../etc/passwd", "secret://a/b", "file:///x", "secret://", "x"])
def test_malformed_references_are_refused(tmp_path: Path, ref: str) -> None:
    store = LocalSecretStore(tmp_path / "s", KEY)
    with pytest.raises(InvalidSecretReference):
        store.get(ref)


def test_a_stored_secret_round_trips_under_a_labelled_derivation(tmp_path: Path) -> None:
    """The Fernet key is derived with HKDF under a purpose label and its own salt, not a plain SHA-256 of a fixed
    prefix: the session secret also signs CSRF tokens and idempotency keys."""
    store = LocalSecretStore(tmp_path / "s", KEY)
    ref = store.put("sk-test-secret-value")
    assert store.get(ref) == "sk-test-secret-value"
    bare = base64.urlsafe_b64encode(hashlib.sha256(b"tracex-secret-store" + KEY).digest())
    key_in_use = base64.urlsafe_b64encode(store._fernet._signing_key + store._fernet._encryption_key)
    assert key_in_use != bare, "the Fernet key must not be a bare SHA-256 of a fixed prefix and the session secret"


def test_rotating_the_session_secret_orphans_every_stored_key(tmp_path: Path) -> None:
    """The documented consequence of deriving from the session secret: a rotation makes stored model keys unreadable,
    which is "secret not available" to the caller and has to be re-entered."""
    root = tmp_path / "s"
    ref = LocalSecretStore(root, KEY).put("sk-test-secret-value")
    with pytest.raises(SecretStoreMissing, match="not available"):
        LocalSecretStore(root, b"different-key-material").get(ref)
