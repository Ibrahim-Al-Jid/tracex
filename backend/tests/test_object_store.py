"""The local object store under two workers (ADR-027): deleting the same key twice at once is not an error.

The purge is the only caller of ``delete_all_versions``, and two purge passes can name the same project, so the
adapter has to behave like the object store it stands in for: deleting a version that is already gone is a no-op,
not a failure. The test drives two threads at one key, which is the shape the purge race has.
"""
from __future__ import annotations

import threading

from tracex.infrastructure.storage.objects import LocalObjectStore

KEY = "projects/00000000-0000-0000-0000-000000000001/uploads/intent.zip"


def race(store: LocalObjectStore, key: str) -> list[int]:
    barrier = threading.Barrier(2)
    removed: list[int] = []

    def worker() -> None:
        barrier.wait()
        removed.append(store.delete_all_versions(key))

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return removed


def test_two_workers_deleting_one_key_remove_it_once_and_do_not_raise(tmp_path) -> None:
    store = LocalObjectStore(tmp_path / "obj")
    store.put(KEY, b"archive")

    removed = race(store, KEY)

    # Each version is removed by exactly one worker, so the counts add up to the versions that were there.
    assert sorted(removed) == [0, 1]
    assert store.list_keys("projects/00000000-0000-0000-0000-000000000001") == []


def test_deleting_a_key_that_is_already_gone_is_a_no_op(tmp_path) -> None:
    store = LocalObjectStore(tmp_path / "obj")

    assert store.delete_all_versions(KEY) == 0

    store.put(KEY, b"archive")
    assert store.delete_all_versions(KEY) == 1
    assert store.delete_all_versions(KEY) == 0
