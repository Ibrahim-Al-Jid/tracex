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
import time
from collections.abc import Callable, Iterator
from functools import partial
from secrets import randbelow
from typing import IO, Any, cast

from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    ConnectionClosedError,
    ConnectTimeoutError,
    EndpointConnectionError,
    IncompleteReadError,
    ReadTimeoutError,
    ResponseStreamingError,
)

from tracex.infrastructure.storage.checksums import sha256_bytes
from tracex.infrastructure.storage.objects import _KEY, ObjectNotFound, ObjectStoreError, ObjectUnavailable, StoredObject

log = logging.getLogger("tracex.objects.s3")

#: One read buffer for a streamed upload, and the size a multipart upload switches to the SDK's own uploader.
_COPY_CHUNK = 1 << 20

# What the service answers for a version that is not there: gone is gone, and a retry does not change it.
_MISSING = frozenset({"NoSuchKey", "NoSuchVersion", "404", "NotFound"})
_NO_SUCH_BUCKET = frozenset({"NoSuchBucket"})

# What the service answers when it could not serve the call *now*: throttling, a server fault, a connection that was
# dropped. These are the only ones worth retrying, and they are the only ones the retry loop touches.
_TRANSIENT = frozenset({"SlowDown", "Throttle", "Throttling", "ThrottlingException", "RequestTimeout",
                        "RequestTimeoutException", "RequestTimeTooSkewed", "InternalError", "ServiceUnavailable",
                        "500", "502", "503", "504", "ConnectionClosedError", "EndpointConnectionError",
                        "ReadTimeoutError", "ConnectTimeoutError"})

#: The SDK's own connection failures. They are ``BotoCoreError``s rather than ``ClientError``s - the service never
#: answered, so there is no error code to classify - and every one of them is worth another attempt: the store was not
#: reached, or the body stopped arriving, which says nothing about whether the bytes are there.
#:
#: The last two are what a dropped body raises, which is why they are here rather than left to ``ReadTimeoutError``:
#: ``ResponseStreamingError`` is a connection reset mid-body and ``IncompleteReadError`` is a body shorter than its
#: declared length. Without them a dropped body was a plain ``ObjectStoreError`` after one attempt, which ingestion
#: turned into "object_missing" and the diagnostics route into a 404 - the caller told the object was gone when the
#: answer is to try again.
_CONNECTION_ERRORS = (EndpointConnectionError, ConnectTimeoutError, ReadTimeoutError, ConnectionClosedError,
                      ResponseStreamingError, IncompleteReadError)

#: Attempts one call may make, and the wall time it may spend doing so. Both are small on purpose: a caller waiting on
#: an upload is waiting on the request, and a store that is down for seconds is the caller's to retry, not ours to hide.
_RETRY_ATTEMPTS = 3
_RETRY_BUDGET_SECONDS = 2.0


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
        result, body = cast("tuple[Any, bytes]",
                            self._retrying(lambda: self._get_bytes(key, version), "object version not found"))
        expected = self._digest_of(result)
        actual = sha256_bytes(body)
        if expected is not None and expected != actual:
            raise ObjectStoreError("object bytes do not match the digest recorded with them")
        return body

    def _get_bytes(self, key: str, version: str) -> tuple[Any, bytes]:
        """One get, body included, so a failure while the body is being read is classified like any other.

        The read used to sit outside the call that could fail, so a connection dropped mid-body escaped as a raw SDK
        exception: the caller saw a 500 instead of "the store could not be read, try again".
        """
        result = self.client.get_object(Bucket=self.bucket, Key=key, VersionId=version)
        body: bytes = result["Body"].read()
        return result, body

    def head(self, key: str, version: str) -> StoredObject:
        self._check(key)
        result = self._retrying(lambda: self.client.head_object(Bucket=self.bucket, Key=key, VersionId=version),
                                "object version not found")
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
            self._retrying(partial(self.client.delete_objects, Bucket=self.bucket,
                                   Delete={"Objects": targets, "Quiet": False}), "object version not found")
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
                page = self._retrying(partial(self.client.list_objects_v2, **kwargs),
                                      "the object store could not be listed")
            except ObjectStoreError as exc:  # a missing bucket is an empty listing, not a failure
                if exc.code in _NO_SUCH_BUCKET:
                    return []
                raise
            for item in page.get("CommonPrefixes", []) or []:
                name = (item.get("Prefix") or "").rstrip("/")
                if name:
                    found.add(name)
            token = page.get("NextContinuationToken")
            if not page.get("IsTruncated") or not token:
                return sorted(found)

    # --- internals --------------------------------------------------------------------------------------------

    def _put(self, key: str, body: Any, size: int, digest: str) -> StoredObject:
        result = self._retrying(lambda: self.client.put_object(
            Bucket=self.bucket, Key=key, Body=body, ContentLength=size,
            ChecksumSHA256=base64.b64encode(bytes.fromhex(digest)).decode("ascii"),
            Metadata={"sha256": digest}), "the object could not be written")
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
            page = self._retrying(partial(self.client.list_object_versions, **kwargs), "object version not found")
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
    def _code(exc: Exception) -> str:
        response = getattr(exc, "response", None)
        return str(response.get("Error", {}).get("Code", "")) if isinstance(response, dict) else ""

    def _error(self, exc: Exception, missing: str) -> ObjectStoreError:
        """The failure this call answers with: missing, transient, or anything else.

        The distinction is the point of the port's two subclasses. A 404 that becomes a retryable 503 makes a person
        wait for an answer that will never change, and a throttled read that becomes a 404 tells them their data is
        gone when it is not.
        """
        if isinstance(exc, _CONNECTION_ERRORS):
            unreachable: ObjectStoreError = ObjectUnavailable(
                f"the object store could not be reached: {type(exc).__name__}")
            unreachable.code = type(exc).__name__
            return unreachable
        code = self._code(exc)
        if code in _MISSING:
            failure: ObjectStoreError = ObjectNotFound(missing)
        elif code in _TRANSIENT:
            failure = ObjectUnavailable(f"object store call failed: {code}")
        else:
            failure = ObjectStoreError(f"object store call failed: {code or 'unknown error'}")
        failure.code = code
        return failure

    def _retrying(self, call: Callable[[], Any], missing: str) -> Any:
        """Run one store call, retrying only the failures that are worth retrying.

        Bounded twice over: a few attempts, and a wall-time budget, with jitter between them so a store that is
        throttling a whole fleet does not get every worker back at the same moment. When the budget or the attempts run
        out the last transient failure is raised, which is ``ObjectUnavailable``: the caller answers "try again",
        never "it is gone".
        """
        deadline = time.monotonic() + _RETRY_BUDGET_SECONDS
        attempt = 0
        while True:  # every way out of this loop is a return or a raise: there is no fall-through to write
            attempt += 1
            try:
                return call()
            except (ClientError, BotoCoreError) as exc:
                if isinstance(exc, BotoCoreError) and not isinstance(exc, _CONNECTION_ERRORS):
                    # NoCredentialsError, ParamValidationError and the rest are faults in our own call, not a store
                    # that is busy. They keep the answer they had before this retry existed - the API's 500 - instead
                    # of becoming "try again" here and "your upload was rejected" or "your output was purged" further
                    # up, which is a wrong answer about the user's data.
                    raise
                failure = self._error(exc, missing)
                if not isinstance(failure, ObjectUnavailable) or attempt >= _RETRY_ATTEMPTS \
                        or time.monotonic() >= deadline:
                    raise failure from None
                # Jitter comes from the OS, not from a seeded generator: two workers restarted together must not back
                # off in step. Nothing here is a secret, so the source is only about not sharing a stream.
                jitter = 0.5 + randbelow(1000) / 1000
                time.sleep(min(0.05 * (2 ** attempt) * jitter, max(0.0, deadline - time.monotonic())))

    @staticmethod
    def _check(key: str) -> None:
        if not _KEY.match(key) or ".." in key.split("/"):
            raise ObjectStoreError("invalid object key")

    @staticmethod
    def _check_prefix(prefix: str) -> None:
        if prefix.startswith("/") or ".." in prefix.split("/"):
            raise ObjectStoreError("invalid object prefix")
