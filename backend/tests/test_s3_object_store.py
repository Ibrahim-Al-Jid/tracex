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

import pytest
from botocore.exceptions import ClientError

from tracex.infrastructure.storage.checksums import sha256_bytes
from tracex.infrastructure.storage.objects import LocalObjectStore, ObjectStoreError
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
