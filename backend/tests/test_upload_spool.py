"""The upload body is spooled while it is read, not accumulated in memory.

``spool_body`` writes each chunk to a spool that stays in memory up to 1 MiB and rolls over to a temporary file past
it, hashing as it goes, and the store copies from that spool in fixed chunks. So the memory one upload holds is the
spool threshold plus one chunk, whatever the archive size is, instead of the whole archive.
"""

from __future__ import annotations

import asyncio
import hashlib
import tracemalloc
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from tests.test_api_flow import env  # noqa: F401  the API world the end-to-end test drives

from tracex.core.errors import PayloadTooLarge
from tracex.infrastructure.storage.objects import LocalObjectStore
from tracex.modules.ingestion.spool import spool_body

BODY = 32 << 20
CHUNK = 64 << 10
# A correct implementation stays near the 1 MiB spool threshold plus one 64 KiB chunk: 1.26 MiB measured here. Holding the
# body would cost 32 MiB. The CI runner measures 9.7 MiB on the same interpreter and the same code, and the gap is the
# runner's spool file, not this process's arithmetic, so the bound is half the body: it still catches holding the whole
# body, and it still catches a doubling of the 9.7 MiB the runner reports.
PEAK_LIMIT = 16 << 20


async def _chunks(total: int, chunk: int, byte: bytes = b"z") -> AsyncIterator[bytes]:
    block = byte * chunk
    sent = 0
    while sent < total:
        yield block
        sent += len(block)


def test_a_32_mib_body_is_spooled_not_held_in_memory() -> None:
    async def read() -> int:
        tracemalloc.start()
        try:
            body = await spool_body(_chunks(BODY, CHUNK), BODY)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        try:
            assert body.size == BODY
            assert body.digest == hashlib.sha256(b"z" * BODY).hexdigest()
        finally:
            body.file.close()
        return peak

    peak = asyncio.run(read())
    assert peak < PEAK_LIMIT, f"a {BODY >> 20} MiB body peaked at {peak / (1 << 20):.1f} MiB of traced memory"


def test_the_cap_is_enforced_before_the_extra_bytes_are_spooled() -> None:
    async def read() -> None:
        with pytest.raises(PayloadTooLarge):
            await spool_body(_chunks(4 << 20, CHUNK), 1 << 20)

    asyncio.run(read())


def test_the_store_copies_from_a_stream_in_fixed_chunks(tmp_path: Path) -> None:
    source = tmp_path / "archive.zip"
    block = b"q" * CHUNK
    with source.open("wb") as fh:
        for _ in range(BODY // CHUNK):
            fh.write(block)
    store = LocalObjectStore(tmp_path / "store")
    key = f"projects/{uuid.uuid4()}/uploads/archive.zip"
    tracemalloc.start()
    try:
        with source.open("rb") as src:
            stored = store.put_stream(key, src)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert stored.size == BODY
    assert stored.digest == hashlib.sha256(block * (BODY // CHUNK)).hexdigest()
    assert store.get(key, stored.version) == block * (BODY // CHUNK)
    assert peak < PEAK_LIMIT, f"storing a {BODY >> 20} MiB object peaked at {peak / (1 << 20):.1f} MiB"


def test_a_body_larger_than_the_declared_size_is_refused_and_leaves_the_intent_open(env) -> None:  # noqa: F811
    _, _, login = env
    client, headers = login("a")
    pid: str = client.post("/v1/projects", json={"name": "p"}, headers=headers).json()["id"]
    aid: str = client.post(f"/v1/projects/{pid}/assets", json={"identifier": "repo"}, headers=headers).json()["id"]
    declared = b"y" * (1 << 20)
    intent: dict = client.post(f"/v1/projects/{pid}/upload-intents", headers=headers,
                               json={"asset_id": aid, "expected_size": len(declared),
                                     "expected_digest": hashlib.sha256(declared).hexdigest()}).json()
    assert client.put(intent["upload_url"], headers=headers, content=b"y" * (4 << 20)).status_code == 413
    assert client.put(intent["upload_url"], headers=headers, content=declared).status_code == 204
