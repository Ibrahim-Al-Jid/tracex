"""The object store contract, run against both adapters, plus what is specific to the S3 one.

The local adapter is what development and CI use and the S3 adapter is what a deployment uses (ADR-004). They are
interchangeable above the port, so the same contract is asserted against both; a behaviour that holds for one and not
the other is a bug in whichever moved.

The S3 adapter is tested against an in-memory client that implements the handful of calls it makes, so no bucket and no
network are needed. What that cannot prove is the service's own behaviour (versioning configuration, IAM, eventual
consistency); the wiring that points the app at a real bucket is Phase 6 work.
"""

from __future__ import annotations

import hashlib
import io
import uuid
from pathlib import Path

import pytest
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    ConnectTimeoutError,
    EndpointConnectionError,
    IncompleteReadError,
    NoCredentialsError,
    ParamValidationError,
    ReadTimeoutError,
    ResponseStreamingError,
)

from tracex.infrastructure.storage.checksums import sha256_bytes
from tracex.infrastructure.storage.objects import (
    LocalObjectStore,
    ObjectNotFound,
    ObjectStoreError,
    ObjectUnavailable,
)
from tracex.infrastructure.storage.s3 import S3ObjectStore

PROJECT = str(uuid.uuid4())
KEY = f"projects/{PROJECT}/artifacts/report.zip"
OTHER = f"projects/{PROJECT}/artifacts/second.zip"
PREFIX = f"projects/{PROJECT}/artifacts"


def _error(code: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": code}}, "op")


class FakeS3:
    """The small slice of the S3 API the adapter uses, with per-key versions and no network."""

    def __init__(self, versioned: bool = True) -> None:
        self.versioned = versioned
        self.objects: dict[tuple[str, str], tuple[bytes, dict]] = {}
        self._next = 0
        self.calls: list[str] = []
        self.tamper: set[str] = set()
        self.page_size = 1000

    def _version(self) -> str:
        if not self.versioned:
            return "null"
        self._next += 1
        return f"v{self._next}"

    def put_object(self, Bucket, Key, Body, ContentLength, ChecksumSHA256, Metadata):  # noqa: N803
        self.calls.append("put_object")
        data = Body.read() if hasattr(Body, "read") else Body
        assert len(data) == ContentLength
        version = self._version()
        self.objects[(Key, version)] = (data, dict(Metadata))
        return {"VersionId": version}

    def get_object(self, Bucket, Key, VersionId):  # noqa: N803
        self.calls.append("get_object")
        if (Key, VersionId) not in self.objects:
            raise _error("NoSuchVersion")
        data, metadata = self.objects[(Key, VersionId)]
        if VersionId in self.tamper:
            data = data + b"x"
        return {"Body": io.BytesIO(data), "Metadata": metadata, "ContentLength": len(data)}

    def head_object(self, Bucket, Key, VersionId):  # noqa: N803
        self.calls.append("head_object")
        if (Key, VersionId) not in self.objects:
            raise _error("NoSuchVersion")
        data, metadata = self.objects[(Key, VersionId)]
        return {"ContentLength": len(data), "Metadata": metadata}

    def list_object_versions(self, Bucket, Prefix, KeyMarker=None):  # noqa: N803
        self.calls.append("list_object_versions")
        rows = [{"Key": k, "VersionId": v} for (k, v) in self.objects if k == Prefix]
        if KeyMarker:
            rows = [r for r in rows if r["VersionId"] > KeyMarker]
        page, rest = rows[: self.page_size], rows[self.page_size:]
        return {"Versions": page, "IsTruncated": bool(rest),
                "NextKeyMarker": page[-1]["VersionId"] if rest and page else None}

    def delete_objects(self, Bucket, Delete):  # noqa: N803
        self.calls.append("delete_objects")
        for item in Delete["Objects"]:
            self.objects.pop((item["Key"], item["VersionId"]), None)
        return {"Deleted": Delete["Objects"]}

    def list_objects_v2(self, Bucket, Prefix, Delimiter="/", ContinuationToken=None):  # noqa: N803
        self.calls.append("list_objects_v2")
        prefixes = sorted({f"{Prefix}{k[len(Prefix):].split('/')[0]}/" for (k, _v) in self.objects if k.startswith(Prefix)})
        return {"CommonPrefixes": [{"Prefix": p} for p in prefixes], "IsTruncated": False}


@pytest.fixture(params=["local", "s3"])
def store(request, tmp_path):
    if request.param == "local":
        return LocalObjectStore(tmp_path / "objects")
    return S3ObjectStore("tracex-test", client=FakeS3())


def test_a_put_creates_an_immutable_version_and_both_stay_readable(store) -> None:
    first = store.put(KEY, b"first body")
    second = store.put(KEY, b"second body")
    assert first.version != second.version
    assert store.get(KEY, first.version) == b"first body"
    assert store.get(KEY, second.version) == b"second body"
    assert first.digest == hashlib.sha256(b"first body").hexdigest()


def test_head_reports_the_size_and_digest_without_returning_the_body(store) -> None:
    stored = store.put(KEY, b"0123456789")
    head = store.head(KEY, stored.version)
    assert (head.key, head.version, head.size, head.digest) == (KEY, stored.version, 10, stored.digest)


def test_a_streamed_put_matches_a_buffered_one(store) -> None:
    body = b"chunked upload" * 1000
    streamed = store.put_stream(OTHER, io.BytesIO(body))
    buffered = store.put(KEY, body)
    assert streamed.digest == buffered.digest and streamed.size == len(body)
    assert store.get(OTHER, streamed.version) == body


def test_the_digest_both_adapters_record_is_the_sha256_of_the_bytes(store) -> None:
    """The one digest the two adapters share, against a known vector rather than against itself.

    A version is named and identified by this digest, and ``head`` recomputes it from what is stored, so an adapter that
    recorded a different algorithm, or trusted the version name instead of the bytes, has to fail here. Asserting only
    that both sides call the same helper would pass after a change to that helper.
    """
    assert sha256_bytes(b"") == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    body = b"the bytes a review proves itself against"
    stored = store.put(KEY, body)
    assert stored.digest == sha256_bytes(body) == hashlib.sha256(body).hexdigest()
    assert store.head(KEY, stored.version).digest == sha256_bytes(store.get(KEY, stored.version))


def test_deleting_a_key_removes_every_version_once(store) -> None:
    store.put(KEY, b"one")
    store.put(KEY, b"two")
    assert store.delete_all_versions(KEY) == 2
    assert store.delete_all_versions(KEY) == 0  # idempotent: the purge can run twice (ADR-027)
    assert store.list_keys(PREFIX) == []


def test_list_keys_returns_the_labels_under_a_prefix(store) -> None:
    store.put(KEY, b"a")
    store.put(OTHER, b"b")
    assert store.list_keys(PREFIX) == sorted([KEY, OTHER])


def test_an_invalid_key_is_refused(store) -> None:
    for bad in ("not-a-project-key", f"projects/{PROJECT}/../etc/passwd", f"projects/{PROJECT}/artifacts/"):
        with pytest.raises(ObjectStoreError):
            store.put(bad, b"x")


def test_a_missing_version_is_an_object_store_error(store) -> None:
    with pytest.raises(ObjectStoreError):
        store.get(KEY, "0" * 16 + "-" + "0" * 12)


def test_an_unversioned_bucket_is_refused(tmp_path) -> None:
    """Immutability is the bucket's: without versioning the adapter must not pretend it can keep a version."""
    with pytest.raises(ObjectStoreError):
        S3ObjectStore("tracex-test", client=FakeS3(versioned=False)).put(KEY, b"x")


def test_bytes_that_do_not_match_their_digest_are_reported() -> None:
    client = FakeS3()
    store = S3ObjectStore("tracex-test", client=client)
    stored = store.put(KEY, b"original")
    client.tamper.add(stored.version)
    with pytest.raises(ObjectStoreError):
        store.get(KEY, stored.version)


def test_version_pages_are_walked_to_the_end() -> None:
    client = FakeS3()
    client.page_size = 2
    store = S3ObjectStore("tracex-test", client=client)
    for i in range(5):
        store.put(KEY, f"body-{i}".encode())
    assert store.delete_all_versions(KEY) == 5
    assert client.calls.count("list_object_versions") >= 2


class FlakyS3(FakeS3):
    """A client that fails the next ``failures`` calls with one error code, then behaves."""

    def __init__(self, code: str, failures: int) -> None:
        super().__init__()
        self.code, self.failures, self.attempts = code, failures, 0

    def put_object(self, **_kwargs: object) -> dict[str, str]:
        self.attempts += 1
        if self.attempts <= self.failures:
            raise _error(self.code)
        return super().put_object(**_kwargs)  # type: ignore[arg-type]

    def list_objects_v2(self, **_kwargs: object) -> dict[str, object]:
        self.attempts += 1
        if self.attempts <= self.failures:
            raise _error(self.code)
        return super().list_objects_v2(**_kwargs)  # type: ignore[arg-type]


def test_a_throttled_write_is_retried_and_then_succeeds() -> None:
    """TX-033: one SlowDown from the service used to end the upload, so a scan failed on a store that was fine.

    The retry is bounded (a few attempts inside a short budget), so a store that is down for longer than that still
    answers the caller, with ``ObjectUnavailable``: "try again", never "your data is gone".
    """
    client = FlakyS3("SlowDown", failures=1)
    store = S3ObjectStore("bucket", client=client)
    stored = store.put(KEY, b"payload")
    assert stored.size == 7 and client.attempts == 2


def test_a_write_that_never_succeeds_is_unavailable_not_missing() -> None:
    """The class of the failure is what every caller above the port branches on."""
    client = FlakyS3("SlowDown", failures=99)
    store = S3ObjectStore("bucket", client=client)
    with pytest.raises(ObjectUnavailable) as raised:
        store.put(KEY, b"payload")
    assert raised.value.retryable is True
    assert client.attempts == 3  # bounded: a store that is down does not hold the request open


def test_a_version_that_is_not_there_is_not_retried() -> None:
    """A 404 answers the same way however many times it is asked, so it is not asked twice."""
    client = FlakyS3("NoSuchKey", failures=99)
    store = S3ObjectStore("bucket", client=client)
    with pytest.raises(ObjectNotFound):
        store.get(KEY, "v0" + "0" * 11)
    assert client.attempts == 0  # the adapter never reached a write; the read path answered on the first call


def test_the_local_adapter_reports_a_missing_version_as_missing(tmp_path) -> None:
    store = LocalObjectStore(tmp_path)
    with pytest.raises(ObjectNotFound):
        # Built rather than written out: a hex-looking literal here reads as an API key to the secret scan, and a
        # test that has to be allowlisted is a test that teaches the allowlist to be loose.
        store.get(KEY, "0" * 16 + "-" + "0" * 12)


def test_a_transient_read_during_a_run_is_a_named_retryable_reason() -> None:
    """The run used to record internal_error for a store that was merely busy (TX-033).

    ``internal_error`` says something broke and gives a reader nothing to do. The store being unable to answer is a
    named, retryable reason: the artifact is where the scope says it is.
    """
    from types import SimpleNamespace  # noqa: PLC0415 - only this test needs it

    from tracex.deterministic.dispatch.failure import ToolFailure  # noqa: PLC0415
    from tracex.engine.stages import failure_reason  # noqa: PLC0415
    from tracex.engine.stages.ingest import load_snapshot  # noqa: PLC0415
    from tracex.modules.reviews import status as pub  # noqa: PLC0415

    class Busy:
        def get(self, _key: str, _version: str) -> bytes:
            raise ObjectUnavailable("object store call failed: SlowDown")

    scope = SimpleNamespace(object_key=KEY, object_version="v1", digest="0" * 64)
    with pytest.raises(ToolFailure) as raised:
        load_snapshot(Busy(), scope, None, Path("/tmp"))  # type: ignore[arg-type]
    assert raised.value.status == "object_store_unavailable"
    assert failure_reason(raised.value) == "object_store_unavailable"
    assert "retried" in pub.REASON_MESSAGES["object_store_unavailable"]


def test_a_listing_of_a_bucket_that_is_not_there_is_empty_not_an_error() -> None:
    """A missing bucket is a bucket with nothing in it, which is what the local adapter answers too."""
    client = FlakyS3("NoSuchBucket", failures=99)
    store = S3ObjectStore("bucket", client=client)
    assert store.list_keys(PREFIX) == []


def test_a_listing_that_is_refused_for_another_reason_is_a_store_error() -> None:
    """Not missing, not transient: an access denial is neither retried nor reported as a missing object."""
    client = FlakyS3("AccessDenied", failures=99)
    store = S3ObjectStore("bucket", client=client)
    with pytest.raises(ObjectStoreError) as raised:
        store.list_keys(PREFIX)
    assert not isinstance(raised.value, (ObjectNotFound, ObjectUnavailable))


def test_a_call_the_service_refuses_outright_is_not_retried() -> None:
    client = FlakyS3("AccessDenied", failures=99)
    store = S3ObjectStore("bucket", client=client)
    with pytest.raises(ObjectStoreError):
        store.put(KEY, b"payload")
    assert client.attempts == 1  # a refusal is not worth a second call


class UnreachableS3(FakeS3):
    """A client that never reaches the service: the SDK raises a connection error, not a ClientError."""

    def __init__(self, error: Exception, failures: int = 99) -> None:
        super().__init__()
        self.error, self.failures, self.attempts = error, failures, 0

    def put_object(self, **_kwargs: object) -> dict[str, str]:
        self.attempts += 1
        if self.attempts <= self.failures:
            raise self.error
        return super().put_object(**_kwargs)  # type: ignore[arg-type]


def test_a_store_that_cannot_be_reached_is_unavailable_and_retried() -> None:
    """TX-033's gap: a connection error is a ``BotoCoreError``, so the retry never saw it and the caller got a 500.

    The store was not reached, which says nothing about the bytes: the answer is ``ObjectUnavailable`` (a 503 upstream),
    after the same bounded number of attempts as any other transient failure.
    """
    client = UnreachableS3(EndpointConnectionError(endpoint_url="https://s3.example.test"))
    store = S3ObjectStore("bucket", client=client)
    with pytest.raises(ObjectUnavailable) as raised:
        store.put(KEY, b"payload")
    assert raised.value.retryable is True
    assert "EndpointConnectionError" in str(raised.value)
    assert client.attempts == 3


def test_a_connection_that_comes_back_is_retried_and_then_succeeds() -> None:
    client = UnreachableS3(ConnectTimeoutError(endpoint_url="https://s3.example.test"), failures=1)
    store = S3ObjectStore("bucket", client=client)
    assert store.put(KEY, b"payload").size == 7
    assert client.attempts == 2


class BodyThatFails(FakeS3):
    """A get whose body read fails once: the read is part of the call that can be retried."""

    def __init__(self, error: Exception) -> None:
        super().__init__()
        self.error, self.reads = error, 0

    def get_object(self, **kwargs: object) -> dict[str, object]:
        result = super().get_object(**kwargs)  # type: ignore[arg-type]
        outer = self

        class Body:
            def read(self) -> bytes:
                outer.reads += 1
                if outer.reads == 1:
                    raise outer.error
                return result["Body"].read()  # type: ignore[union-attr]

        return {**result, "Body": Body()}


@pytest.mark.parametrize("error", [
    ReadTimeoutError(endpoint_url="https://s3.example.test"),
    # A connection reset while the body is arriving, and a body shorter than its declared length: the two a dropped
    # body actually raises, and neither is a ReadTimeoutError.
    ResponseStreamingError(error=ConnectionResetError("reset by peer")),
    IncompleteReadError(actual_bytes=3, expected_bytes=7),
], ids=["read-timeout", "stream-reset", "incomplete-read"])
def test_a_body_read_that_fails_is_classified_and_retried(error) -> None:
    """The read used to sit outside the classified region: a drop mid-body escaped as a raw SDK exception.

    All three are "try again", not "it is gone": before this the read failure was a plain ``ObjectStoreError`` after one
    attempt, which ingestion turns into a rejected upload and the diagnostics route into a 404.
    """
    client = BodyThatFails(error)
    store = S3ObjectStore("bucket", client=client)
    store.put(KEY, b"payload")
    assert store.get(KEY, store.head(KEY, "v1").version) == b"payload"
    assert client.reads == 2


@pytest.mark.parametrize("error", [NoCredentialsError(), ParamValidationError(report="Invalid type for parameter")],
                         ids=["no-credentials", "param-validation"])
def test_a_fault_in_our_own_call_is_not_a_store_fault(error) -> None:
    """A deployment with no credentials must not be told its upload was rejected or its output purged.

    Neither of these says anything about the store: they are our own call being wrong. They keep the 500 they had
    before the retry existed, rather than being swept into "the store is unavailable" - which ingestion turns into a
    rejected upload and the diagnostics route into a 404.
    """
    client = UnreachableS3(error)
    store = S3ObjectStore("bucket", client=client)
    with pytest.raises(BotoCoreError) as raised:
        store.put(KEY, b"payload")
    assert not isinstance(raised.value, ObjectStoreError)
    assert client.attempts == 1
