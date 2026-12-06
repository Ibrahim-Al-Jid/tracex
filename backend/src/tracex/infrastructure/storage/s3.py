"""S3-compatible adapter for the object store port (ADR-004).

The local adapter in ``objects.py`` is what development and CI use; this one is what a deployment uses. Nothing above
the port changes: the keys, the version strings and the ``StoredObject`` shape are the same, so a scan does not know
which adapter it is writing to.

Immutability here is the bucket's, not the adapter's. Bucket versioning is required: a put returns the version id the
service assigned, and a bucket without versioning cannot keep the guarantee that a finalized version is never
replaced, so the adapter refuses to write rather than silently lose it. The digest of the bytes is stored as object
metadata and checked again on read, so a body that changed underneath the store is reported rather than trusted.

Wiring this into the running app (bucket name, region, endpoint, credentials) is Phase 6 work: it needs a real bucket
to point at. Until then the local adapter is the only one the app constructs.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import tempfile
from collections.abc import Iterator
from typing import IO, Any

from botocore.exceptions import ClientError

from tracex.infrastructure.storage.checksums import sha256_bytes
from tracex.infrastructure.storage.objects import _KEY, ObjectStoreError, StoredObject

log = logging.getLogger("tracex.objects.s3")

#: One read buffer for a streamed upload, and the size a multipart upload switches to the SDK's own uploader.
_COPY_CHUNK = 1 << 20

# What the service answers for a version that is not there: gone is gone, and a retry does not change it.
_MISSING = frozenset({"NoSuchKey", "NoSuchVersion", "404", "NotFound"})
_NO_SUCH_BUCKET = frozenset({"NoSuchBucket"})


class S3ObjectStore:
    def __init__(self, bucket: str, *, client: Any = None, region: str | None = None,
                 endpoint_url: str | None = None) -> None:
        if not bucket or "/" in bucket:
            raise ObjectStoreError("a bucket name is required")
        self.bucket = bucket
        self.region = region
        self.endpoint_url = endpoint_url
        self._client = client

    @property
    def client(self) -> Any:
        if self._client is not None:
            return self._client
        import boto3  # noqa: PLC0415  (only a deployment needs the SDK's client)
        from botocore.config import Config  # noqa: PLC0415

        self._client = boto3.client(
            "s3", region_name=self.region, endpoint_url=self.endpoint_url,
            config=Config(connect_timeout=3, read_timeout=10, retries={"total_max_attempts": 3, "mode": "standard"}),
        )
        return self._client

    # --- the port ---------------------------------------------------------------------------------------------

    def put(self, key: str, data: bytes) -> StoredObject:
        self._check(key)
        digest = sha256_bytes(data)
        return self._put(key, data, len(data), digest)

    def put_stream(self, key: str, source: IO[bytes]) -> StoredObject:
        """Spool the stream to a temporary file while hashing it, then upload that.

        The SDK needs a length for a non-seekable body, and a stream has no length until it has been read. Spooling
        keeps one copy buffer in memory whatever the upload size, and the temporary file is removed in every path.
        """
        self._check(key)
        digest = hashlib.sha256()
        size = 0
        with tempfile.TemporaryFile() as spool:
            for chunk in iter(lambda: source.read(_COPY_CHUNK), b""):
                digest.update(chunk)
                spool.write(chunk)
                size += len(chunk)
            spool.seek(0)
            return self._put(key, spool, size, digest.hexdigest())

    def get(self, key: str, version: str) -> bytes:
        self._check(key)
        try:
            result = self.client.get_object(Bucket=self.bucket, Key=key, VersionId=version)
            body: bytes = result["Body"].read()
        except ClientError as exc:
            raise self._error(exc, "object version not found") from None
        expected = self._digest_of(result)
        actual = sha256_bytes(body)
        if expected is not None and expected != actual:
            raise ObjectStoreError("object bytes do not match the digest recorded with them")
        return body

    def head(self, key: str, version: str) -> StoredObject:
        self._check(key)
        try:
            result = self.client.head_object(Bucket=self.bucket, Key=key, VersionId=version)
        except ClientError as exc:
            raise self._error(exc, "object version not found") from None
        digest = self._digest_of(result)
        if digest is None:
            raise ObjectStoreError("object carries no digest, so its bytes cannot be verified")
        return StoredObject(key, version, int(result["ContentLength"]), digest)

    def delete_all_versions(self, key: str) -> int:
        """Remove every version of one key and count the ones this call removed.

        Safe from two workers at once: a version another worker already removed is not counted and does not raise, which
        is the same contract the local adapter keeps for the purge (ADR-027).
        """
        self._check(key)
        removed = 0
        for page in self._version_pages(key):
            versions = [v for v in page.get("Versions", []) if v.get("Key") == key]
            markers = [m for m in page.get("DeleteMarkers", []) if m.get("Key") == key]
            targets = [{"Key": key, "VersionId": v["VersionId"]} for v in versions + markers if v.get("VersionId")]
            if not targets:
                continue
            try:
                self.client.delete_objects(Bucket=self.bucket, Delete={"Objects": targets, "Quiet": False})
            except ClientError as exc:
                raise self._error(exc, "object version not found") from None
            removed += len(versions)
        return removed

    def list_keys(self, prefix: str) -> list[str]:
        """The key prefixes directly under ``prefix`` that hold at least one object, the same answer the local adapter
        gives by listing the directories that contain a file."""
        self._check_prefix(prefix)
        found: set[str] = set()
        token: str | None = None
        while True:
            kwargs: dict[str, Any] = {"Bucket": self.bucket, "Prefix": prefix.rstrip("/") + "/", "Delimiter": "/"}
            if token:
                kwargs["ContinuationToken"] = token
            try:
                page = self.client.list_objects_v2(**kwargs)
            except ClientError as exc:
                if self._code(exc) in _NO_SUCH_BUCKET:
                    return []
                raise self._error(exc, "the object store could not be listed") from None
            for item in page.get("CommonPrefixes", []) or []:
                name = (item.get("Prefix") or "").rstrip("/")
                if name:
                    found.add(name)
            token = page.get("NextContinuationToken")
            if not page.get("IsTruncated") or not token:
                return sorted(found)

    # --- internals --------------------------------------------------------------------------------------------

    def _put(self, key: str, body: Any, size: int, digest: str) -> StoredObject:
        try:
            result = self.client.put_object(
                Bucket=self.bucket, Key=key, Body=body, ContentLength=size,
                ChecksumSHA256=base64.b64encode(bytes.fromhex(digest)).decode("ascii"),
                Metadata={"sha256": digest},
            )
        except ClientError as exc:
            raise self._error(exc, "the object could not be written") from None
        version = result.get("VersionId") if isinstance(result, dict) else None
        if not isinstance(version, str) or not version or version == "null":
            raise ObjectStoreError("the bucket is not versioned, so a version cannot be immutable")
        return StoredObject(key, version, size, digest)

    def _version_pages(self, key: str) -> Iterator[dict[str, Any]]:
        token: str | None = None
        while True:
            kwargs: dict[str, Any] = {"Bucket": self.bucket, "Prefix": key}
            if token:
                kwargs["KeyMarker"] = token
            try:
                page = self.client.list_object_versions(**kwargs)
            except ClientError as exc:
                raise self._error(exc, "object version not found") from None
            yield page
            token = page.get("NextKeyMarker")
            if not page.get("IsTruncated") or not token:
                return

    @staticmethod
    def _digest_of(result: Any) -> str | None:
        metadata = (result or {}).get("Metadata") or {}
        digest = metadata.get("sha256")
        return digest if isinstance(digest, str) and len(digest) == 64 else None

    @staticmethod
    def _code(exc: ClientError) -> str:
        return str(exc.response.get("Error", {}).get("Code", "")) if getattr(exc, "response", None) else ""

    def _error(self, exc: ClientError, missing: str) -> ObjectStoreError:
        code = self._code(exc)
        return ObjectStoreError(missing if code in _MISSING else f"object store call failed: {code or 'unknown error'}")

    @staticmethod
    def _check(key: str) -> None:
        if not _KEY.match(key) or ".." in key.split("/"):
            raise ObjectStoreError("invalid object key")

    @staticmethod
    def _check_prefix(prefix: str) -> None:
        if prefix.startswith("/") or ".." in prefix.split("/"):
            raise ObjectStoreError("invalid object prefix")
