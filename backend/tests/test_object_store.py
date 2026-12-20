"""The local object store under two workers (ADR-027): deleting the same key twice at once is not an error.

The purge is the only caller of ``delete_all_versions``, and two purge passes can name the same project, so the
adapter has to behave like the object store it stands in for: deleting a version that is already gone is a no-op,
not a failure. The test drives two threads at one key, which is the shape the purge race has.
"""
from __future__ import annotations

import hashlib
import io
import os
import threading
from pathlib import Path

import pytest

from tracex.infrastructure.storage.objects import (
    LocalObjectStore,
    ObjectDigestMismatch,
    ObjectNotFound,
    ObjectStoreError,
    ObjectUnavailable,
)

KEY = "projects/00000000-0000-0000-0000-000000000001/uploads/intent.zip"


def race(store: LocalObjectStore, key: str) -> list[int | BaseException]:
    """Both workers run, and each records what it got: a count, or the exception it raised.

    A worker that raised used to vanish into nothing - the list only grew when the call returned - so the assertion
    below failed as `[1] == [0, 1]` and said nothing about why. A race test that swallows the race is worse than none:
    the next reader sees a red shard under load and learns only that a number is missing.
    """
    barrier = threading.Barrier(2)
    outcomes: list[int | BaseException] = []

    def worker() -> None:
        barrier.wait()
        try:
            outcomes.append(store.delete_all_versions(key))
        except BaseException as exc:  # noqa: BLE001 - recorded here, asserted on below with its own text
            outcomes.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return outcomes


def test_two_workers_deleting_one_key_remove_it_once_and_do_not_raise(tmp_path) -> None:
    store = LocalObjectStore(tmp_path / "obj")
    store.put(KEY, b"archive")

    outcomes = race(store, KEY)

    # A worker that raised is named with its own message: this test exists to catch a delete that raises when another
    # worker got there first, and a missing count does not say which.
    failures = [outcome for outcome in outcomes if isinstance(outcome, BaseException)]
    assert failures == [], f"a worker raised inside the race: {[repr(failure) for failure in failures]}"
    # Each version is removed by exactly one worker, so the counts add up to the versions that were there.
    assert sorted(outcomes) == [0, 1]
    assert store.list_keys("projects/00000000-0000-0000-0000-000000000001") == []


def test_deleting_a_key_that_is_already_gone_is_a_no_op(tmp_path) -> None:
    store = LocalObjectStore(tmp_path / "obj")

    assert store.delete_all_versions(KEY) == 0

    store.put(KEY, b"archive")
    assert store.delete_all_versions(KEY) == 1
    assert store.delete_all_versions(KEY) == 0


def test_a_key_that_goes_between_the_check_and_the_listing_is_skipped_not_raised(tmp_path, monkeypatch) -> None:
    """The directory can disappear after ``is_dir()`` and before ``iterdir()``, and that listing raised.

    ``rmdir`` and each ``unlink`` were already guarded, but the listing between them was not: two workers on one key
    could leave one of them with a ``FileNotFoundError`` from ``iterdir()``, which is the failure the race test above
    reported as a missing count rather than as an exception. The window is a few instructions wide, which is why it
    only ever appeared on a loaded shard.
    """
    store = LocalObjectStore(tmp_path / "obj")
    store.put(KEY, b"archive")

    def gone(_self: Path) -> list[Path]:
        raise FileNotFoundError(2, "No such file or directory", KEY)

    monkeypatch.setattr(Path, "iterdir", gone)
    assert store.delete_all_versions(KEY) == 0


# --- the verifying read (ERR-18) ------------------------------------------------------------------

def test_a_verified_read_returns_the_bytes_the_digest_names(tmp_path) -> None:
    store = LocalObjectStore(tmp_path / "obj")
    stored = store.put(KEY, b"archive")

    assert store.get_verified(KEY, stored.version, stored.digest) == b"archive"


def test_a_verified_read_refuses_bytes_that_are_not_the_ones_the_digest_names(tmp_path) -> None:
    """A truncated, replaced or half-copied object used to be handed back as if it were the stored one.

    ``get`` compares nothing, and the version name only carries the first 16 hex characters of the digest, so a
    damaged disk read as a successful review of the wrong bytes. The caller passes the digest from its own row.
    """
    store = LocalObjectStore(tmp_path / "obj")
    stored = store.put(KEY, b"archive")
    (store.root / KEY / stored.version).chmod(0o640)
    (store.root / KEY / stored.version).write_bytes(b"archivX")

    with pytest.raises(ObjectDigestMismatch):
        store.get_verified(KEY, stored.version, stored.digest)
    assert store.get(KEY, stored.version) == b"archivX"  # the unchecked read still hands it back


def test_a_verified_read_of_a_missing_version_says_so(tmp_path) -> None:
    store = LocalObjectStore(tmp_path / "obj")
    stored = store.put(KEY, b"archive")
    store.delete_all_versions(KEY)

    with pytest.raises(ObjectNotFound):
        store.get_verified(KEY, stored.version, stored.digest)


def test_a_digest_mismatch_is_an_object_store_error_and_nothing_else(tmp_path) -> None:
    """The two failures above the port keep their meanings: missing is not retryable, unavailable is."""
    assert issubclass(ObjectDigestMismatch, ObjectStoreError)
    assert not issubclass(ObjectDigestMismatch, ObjectUnavailable)
    assert not issubclass(ObjectDigestMismatch, ObjectNotFound)


# --- one write path (IMP-51) ----------------------------------------------------------------------

def test_put_and_put_stream_write_the_same_shape_of_version(tmp_path) -> None:
    """The two writers share one body, so the sequence they must not drift on is written once.

    A temporary name in the object's own directory, the digest taken as the bytes are written, the version named
    from it, the file read-only at its final name, and nothing temporary left behind.
    """
    store = LocalObjectStore(tmp_path / "obj")
    whole = store.put(KEY, b"archive")
    streamed = store.put_stream(KEY, io.BytesIO(b"archive"))

    assert whole.digest == streamed.digest == hashlib.sha256(b"archive").hexdigest()
    assert whole.size == streamed.size == 7
    assert whole.version[:17] == streamed.version[:17]  # the same digest prefix, a different unique suffix
    assert store.get_verified(KEY, whole.version, whole.digest) == b"archive"
    assert store.get_verified(KEY, streamed.version, streamed.digest) == b"archive"
    leftovers = [p.name for p in (store.root / KEY).iterdir() if p.name.startswith(".tmp-")]
    assert leftovers == []
    for version in (whole.version, streamed.version):
        assert not (store.root / KEY / version).stat().st_mode & 0o200  # never writable at its final name


def test_a_failed_stream_leaves_no_temporary_file_and_no_version(tmp_path) -> None:
    store = LocalObjectStore(tmp_path / "obj")

    class Broken:
        def __init__(self) -> None:
            self.calls = 0

        def read(self, _size: int) -> bytes:
            self.calls += 1
            if self.calls == 1:
                return b"half"
            raise OSError("the client went away")

    with pytest.raises(OSError):
        store.put_stream(KEY, Broken())

    assert list((store.root / KEY).iterdir()) == []


# --- a cheap head and a chunked read (IMP-13) ------------------------------------------------------

def test_head_answers_from_the_directory_entry_without_reading_the_object(tmp_path) -> None:
    """A metadata call used to read the whole object and hash it. It answers from os.stat now.

    The version file is made unreadable, so anything that opens it fails: head still answers, because it never opens
    it. Its digest is empty on purpose, because the 16-hex prefix in the name is not a verified digest.
    """
    store = LocalObjectStore(tmp_path / "obj")
    stored = store.put(KEY, b"archive")
    (store.root / KEY / stored.version).chmod(0o000)

    found = store.head(KEY, stored.version)

    assert (found.size, found.version, found.digest) == (7, stored.version, "")
    with pytest.raises(PermissionError):
        store.get(KEY, stored.version)


def test_a_chunked_read_yields_the_stored_bytes_and_closes_the_file(tmp_path) -> None:
    store = LocalObjectStore(tmp_path / "obj")
    body = b"z" * ((1 << 20) + 17)
    stored = store.put(KEY, body)

    chunks = list(store.get_stream(KEY, stored.version))

    assert len(chunks) > 1, "the read is in fixed chunks, not one piece"
    assert b"".join(chunks) == body


def test_a_verified_read_goes_through_the_chunked_read(tmp_path) -> None:
    store = LocalObjectStore(tmp_path / "obj")
    stored = store.put(KEY, b"archive")

    assert store.get_verified(KEY, stored.version, stored.digest) == b"archive"
    with pytest.raises(ObjectDigestMismatch):
        store.get_verified(KEY, stored.version, hashlib.sha256(b"other").hexdigest())


# --- a directory that goes away during a listing (ERR-26) -----------------------------------------

def test_a_key_directory_that_goes_away_is_skipped_not_raised(tmp_path, monkeypatch) -> None:
    """Two purge workers can name the same project (ADR-027), so one can remove what the other is listing.

    The listing used to call ``iterdir()`` unguarded: the FileNotFoundError left ``list_keys``, left the purge, and
    aborted the whole maintenance pass before every other project was swept.
    """
    store = LocalObjectStore(tmp_path / "obj")
    store.put(KEY, b"archive")
    other = KEY.replace("intent.zip", "other.zip")
    store.put(other, b"another")
    real_scandir = os.scandir

    def gone(directory):  # noqa: ANN001
        if str(directory).endswith("intent.zip"):
            raise FileNotFoundError(2, "No such file or directory", str(directory))
        return real_scandir(directory)

    monkeypatch.setattr(os, "scandir", gone)

    assert store.list_keys("projects/00000000-0000-0000-0000-000000000001") == [other]


def test_a_directory_the_walk_cannot_enter_does_not_abort_the_listing(tmp_path, monkeypatch) -> None:
    store = LocalObjectStore(tmp_path / "obj")
    other = KEY.replace("intent.zip", "kept.zip")
    store.put(other, b"another")
    real_scandir = os.scandir

    def deny(directory):  # noqa: ANN001
        if str(directory).endswith("uploads"):
            raise PermissionError(13, "Permission denied", str(directory))
        return real_scandir(directory)

    monkeypatch.setattr(os, "scandir", deny)

    assert store.list_keys("projects/00000000-0000-0000-0000-000000000001") == []


# --- a listing validates its prefix (IMP-18) -------------------------------------------------------

@pytest.mark.parametrize("prefix", ["", "projects", "projects/not-a-uuid", "/etc", "../..",
                                    "projects/00000000-0000-0000-0000-000000000001/../../..",
                                    "projects/00000000-0000-0000-0000-000000000001/secrets"])
def test_a_prefix_that_is_not_a_project_path_is_refused(tmp_path, prefix) -> None:
    """The one caller is the purge, so a prefix that is not a project path is a bug rather than an empty listing."""
    store = LocalObjectStore(tmp_path / "obj")

    with pytest.raises(ObjectStoreError):
        store.list_keys(prefix)


def test_a_listing_starts_at_its_prefix(tmp_path) -> None:
    store = LocalObjectStore(tmp_path / "obj")
    mine = store.put(KEY, b"archive")
    other_project = KEY.replace("00000000-0000-0000-0000-000000000001", "00000000-0000-0000-0000-000000000002")
    store.put(other_project, b"another")

    project = "/".join(KEY.split("/", 2)[:2])
    assert store.list_keys(project) == [KEY]
    assert store.list_keys("projects/00000000-0000-0000-0000-000000000001/uploads") == [KEY]
    assert store.get_verified(KEY, mine.version, mine.digest) == b"archive"


# --- the key pattern closes on a newline (IMP-36) --------------------------------------------------

def test_a_key_that_ends_in_a_newline_is_refused(tmp_path) -> None:
    """``$`` matches before a final newline, so the pattern accepted a key that created a file named with one."""
    store = LocalObjectStore(tmp_path / "obj")

    with pytest.raises(ObjectStoreError):
        store.put(KEY + "\n", b"archive")
    assert list((store.root).iterdir()) == []


@pytest.mark.parametrize("key", [KEY.replace("uploads/intent.zip", "uploads/./intent.zip"),
                                 KEY.replace("uploads/intent.zip", "uploads/../intent.zip"),
                                 KEY.replace("uploads/intent.zip", "uploads//intent.zip")])
def test_a_key_with_a_dot_segment_is_refused(tmp_path, key) -> None:
    store = LocalObjectStore(tmp_path / "obj")

    with pytest.raises(ObjectStoreError):
        store.put(key, b"archive")


def test_an_empty_object_is_stored_and_read_back(tmp_path) -> None:
    """The write path skips an empty chunk rather than hashing it, and an empty object is still an object."""
    store = LocalObjectStore(tmp_path / "obj")

    stored = store.put(KEY, b"")

    assert (stored.size, stored.digest) == (0, hashlib.sha256(b"").hexdigest())
    assert store.get_verified(KEY, stored.version, stored.digest) == b""


def test_a_project_directory_that_leads_out_of_the_store_is_refused(tmp_path) -> None:
    """A prefix that passes the shape but resolves outside the root is refused by containment, not by the pattern."""
    store = LocalObjectStore(tmp_path / "obj")
    outside = tmp_path / "outside"
    outside.mkdir()
    (store.root / "projects").mkdir(parents=True, exist_ok=True)
    (store.root / "projects" / "00000000-0000-0000-0000-000000000001").symlink_to(outside)

    with pytest.raises(ObjectStoreError):
        store.list_keys("projects/00000000-0000-0000-0000-000000000001")
