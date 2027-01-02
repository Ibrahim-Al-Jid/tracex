"""Private, versioned, immutable object storage port and the local-filesystem adapter.

This module holds the port and the only adapter the application constructs: the local-filesystem store. What the port
promises is ADR-004's: private, immutable, versioned objects with a digest checked on read. A read that has a digest to
check against goes through ``get_verified``, which compares the bytes it read with the digest the caller's row holds and
raises ``ObjectDigestMismatch`` when they differ; a plain ``get`` cannot check anything and says so. The version name
carries the first 16 hex characters of the digest, so ``_file`` also refuses a name that does not match the bytes it is
about to serve, and that is a 64-bit check rather than verification: ``get_verified`` is the verification.
``tests/test_object_store.py`` holds the adapter to all of it.
Keys are opaque and project-scoped (Blueprint 03): ``projects/{project_id}/...``.
A put never overwrites: every put creates a new immutable version identified by its content digest
plus a unique suffix, so a finalized version cannot be replaced by a retried upload.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import tempfile
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Protocol

log = logging.getLogger("tracex.objects")

_KEY = re.compile(r"^projects/[0-9a-f-]{36}/(artifacts|runs|uploads)/[A-Za-z0-9._/-]{1,200}\Z")
#: A listing starts at a project or at a category inside one; a key directory is as deep as its key is.
_PREFIX = re.compile(r"^projects/[0-9a-f-]{36}(?:/(?:artifacts|runs|uploads)(?:/[A-Za-z0-9._/-]{1,200})?)?\Z")
#: A version file's name: the digest prefix and the unique suffix ``_write`` gives it.
_VERSION = re.compile(r"[0-9a-f]{16}-[0-9a-f]{12}")
_COPY_CHUNK = 1 << 20


class ObjectStoreError(Exception):
    """A call to the object store failed.

    ``code`` is the service's own code when the failure came from one, empty when it did not: a caller that has to
    treat one code differently (a missing bucket on a listing is an empty listing) reads it instead of the message.

    Two failures need different answers from everything above the port, so they have their own types: the object is
    not there (nothing a retry can change) and the store could not be reached or refused the call for now (worth
    retrying, and the data may be perfectly fine). Anything else stays this type.
    """

    code: str = ""


class ObjectNotFound(ObjectStoreError):
    """The key or version is not in the store. A retry returns the same answer."""


class ObjectDigestMismatch(ObjectStoreError):
    """The bytes in the store are not the bytes the caller's row says they are.

    A truncated, replaced or half-copied object is handed back by a plain read as if it were the stored one, and the
    readers of this store are the source snapshot a review analyses, a cached report PDF and a tool's raw output: a
    damaged disk would become a successful review of the wrong bytes. The caller passes the digest it already read
    from its own row, and a mismatch is this type rather than a silent success.
    """


class ObjectUnavailable(ObjectStoreError):
    """The store could not be reached, or answered that it cannot serve the call right now.

    Retryable by definition: the bytes may exist and be intact, so nothing above the port may turn this into "the
    object is missing" or into a rejected upload.
    """

    retryable = True


@dataclass(frozen=True)
class StoredObject:
    key: str
    version: str
    size: int
    digest: str


class ObjectStore(Protocol):
    def put(self, key: str, data: bytes) -> StoredObject: ...
    def put_stream(self, key: str, source: IO[bytes]) -> StoredObject: ...
    def get(self, key: str, version: str) -> bytes: ...
    def get_stream(self, key: str, version: str) -> Iterator[bytes]: ...
    def get_verified(self, key: str, version: str, expected_digest: str) -> bytes: ...
    def head(self, key: str, version: str) -> StoredObject: ...
    def delete_version(self, key: str, version: str) -> None: ...
    def delete_all_versions(self, key: str) -> int: ...
    def list_keys(self, prefix: str) -> list[str]: ...


class LocalObjectStore:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _dir(self, key: str) -> Path:
        # \Z rather than $: $ matches before a trailing newline, so a key ending in one passed the pattern and created
        # a file whose name carried the newline (IMP-36). The segments are checked for "." and ".." by name, because
        # the pattern allows both characters and only the resolve below would catch ".." by accident.
        if not _KEY.match(key) or {"", ".", ".."} & set(key.split("/")):
            raise ObjectStoreError("invalid object key")
        path = (self.root / key).resolve()
        if self.root not in path.parents:
            raise ObjectStoreError("key escapes store root")
        return path

    def _write(self, key: str, chunks: Iterable[bytes]) -> StoredObject:
        """Store ``chunks`` as one new immutable version of ``key`` and return what was written.

        The two public writers differ only in where their bytes come from, and the sequence they share is the part
        that must not drift: a temporary name in the object's own directory, hashed as it is written, fsynced before
        the rename so a crash cannot leave a short version behind, the read-only mode set after the rename so the
        file is never briefly writable at its final name, and the temporary file removed if anything raises. One
        body holds that sequence, so a change to it is a change to both writers (IMP-51).
        """
        directory = self._dir(key)
        directory.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        size = 0
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as fh:
                for chunk in chunks:
                    if not chunk:
                        continue
                    digest.update(chunk)
                    fh.write(chunk)
                    size += len(chunk)
                fh.flush()
                os.fsync(fh.fileno())
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        hexdigest = digest.hexdigest()
        version = f"{hexdigest[:16]}-{uuid.uuid4().hex[:12]}"
        final = directory / version
        os.rename(tmp, final)
        os.chmod(final, 0o440)
        return StoredObject(key, version, size, hexdigest)

    def put(self, key: str, data: bytes) -> StoredObject:
        return self._write(key, [data])

    def put_stream(self, key: str, source: IO[bytes]) -> StoredObject:
        """Store the bytes read from ``source``. The copy is hashed as it is written, so an upload of any size costs
        one copy buffer and never a copy of the whole body in memory."""
        return self._write(key, iter(lambda: source.read(_COPY_CHUNK), b""))

    def _file(self, key: str, version: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{16}-[0-9a-f]{12}", version):
            raise ObjectStoreError("invalid object version")
        path = self._dir(key) / version
        if not path.is_file():
            raise ObjectNotFound("object version not found")
        return path

    def get(self, key: str, version: str) -> bytes:
        """The stored bytes, unchecked: the caller has no digest to compare them with."""
        return self._file(key, version).read_bytes()

    def get_stream(self, key: str, version: str) -> Iterator[bytes]:
        """The stored bytes in fixed chunks, for a caller that does not need them all at once (IMP-13).

        The file is opened when the iteration starts and closed when it ends or the caller stops early, so the
        chunks are valid for the life of the iterator and nothing is held afterwards.
        """
        with self._file(key, version).open("rb") as fh:
            yield from iter(lambda: fh.read(_COPY_CHUNK), b"")

    def get_verified(self, key: str, version: str, expected_digest: str) -> bytes:
        """The stored bytes, refused unless they are the ones ``expected_digest`` names (ERR-18).

        ``expected_digest`` is the digest of the bytes that were stored, as the caller's own row records it
        (``artifact_versions.digest``, ``exports.digest``, ``tool_runs.output_digest``). A row that carries no digest
        cannot verify anything and reads with ``get`` instead, which is why the contract says null means unverified.
        """
        digest = hashlib.sha256()
        parts: list[bytes] = []
        for chunk in self.get_stream(key, version):
            digest.update(chunk)
            parts.append(chunk)
        if digest.hexdigest() != expected_digest:
            raise ObjectDigestMismatch("stored object does not match its recorded digest")
        return b"".join(parts)

    def head(self, key: str, version: str) -> StoredObject:
        """The object's size and version from the directory entry, without reading it (IMP-13).

        ``digest`` is left empty on purpose. The version name carries the first 16 hex characters of the digest, and
        filling the field from it would hand a caller a 64-bit prefix that reads as a verified digest: a caller that
        wants a digest to trust reads the object with ``get_verified``.
        """
        size = self._file(key, version).stat().st_size
        return StoredObject(key, version, size, "")

    def delete_version(self, key: str, version: str) -> None:
        """An earlier sweep can only unlink its own version, even if the key has since been refreshed."""
        try:
            path = self._file(key, version)
            path.chmod(0o640)  # Windows cannot unlink a read-only version.
            path.unlink()
        except (ObjectNotFound, FileNotFoundError):
            return

    def delete_all_versions(self, key: str) -> int:
        """Remove every version of one key, and count the versions this call actually removed.

        Deleting is idempotent and safe to do from two workers at once: a version another worker already removed is
        skipped rather than raising, and a directory that has gone or that still holds a version written by a
        concurrent upload is left for the next pass. The purge is the only caller, and two purge passes can name the
        same project (ADR-027), so the alternative is a crash in one of them.
        """
        directory = self._dir(key)
        if not directory.is_dir():
            return 0
        count = 0
        try:
            entries = list(directory.iterdir())
        except FileNotFoundError:
            return 0  # the other worker removed the directory between the check above and this listing
        for f in entries:
            try:
                f.chmod(0o640)
                f.unlink()
            except FileNotFoundError:
                continue  # another worker removed this version first
            count += 1
        try:
            directory.rmdir()
        except FileNotFoundError:
            pass
        except OSError:
            log.warning("object directory %s still holds versions; a later pass removes them", directory)
        return count

    def _prefix(self, prefix: str) -> Path:
        """The directory a listing starts from, refused unless it is a project path inside the store (IMP-18).

        ``list_keys`` takes a prefix from its caller and walked the store with it unchecked; its one caller is the
        purge, and a prefix that is not a project path is a bug in that caller rather than an empty listing.
        """
        if not _PREFIX.fullmatch(prefix) or {"", ".", ".."} & set(prefix.split("/")):
            raise ObjectStoreError("invalid object key prefix")
        path = (self.root / prefix).resolve()
        if self.root not in path.parents:
            raise ObjectStoreError("prefix escapes store root")
        return path

    def list_keys(self, prefix: str) -> list[str]:
        """Every key under ``prefix`` that still holds a version.

        The walk starts at the prefix rather than at the store root, and takes one listing per directory: a directory
        is a key when it holds at least one version file, so the answer comes from the same pass that found it. A
        directory that disappears mid-walk is skipped rather than raised, because two purge workers can name the same
        project (ADR-027) and one removing what the other is listing is the ordinary race (ERR-26).
        """
        base = self._prefix(prefix)
        keys: list[str] = []
        pending = [base]
        while pending:
            directory = pending.pop()
            try:
                with os.scandir(directory) as entries:
                    holds_a_version = False
                    for entry in entries:
                        if entry.is_dir(follow_symlinks=False):
                            pending.append(Path(entry.path))
                        elif _VERSION.fullmatch(entry.name):
                            holds_a_version = True
            except (FileNotFoundError, NotADirectoryError):
                continue  # it went away while the listing was walking it: the next pass removes what is left
            except OSError:
                log.warning("an object directory could not be listed; a later pass removes what is left",
                            extra={"fields": {"path": str(directory)}})
                continue
            relative = str(directory.relative_to(self.root))
            if holds_a_version and _KEY.fullmatch(relative):
                keys.append(relative)
        return sorted(keys)
