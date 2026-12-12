"""The upload body is spooled while it is read, not accumulated in memory.

``spool_body`` writes each chunk to a spool that stays in memory up to 1 MiB and rolls over to a temporary file past
it, hashing as it goes, and the store copies from that spool in fixed chunks. So the memory one upload holds is the
spool threshold plus one chunk, whatever the archive size is, instead of the whole archive.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import subprocess
import sys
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
# A correct implementation stays near the 1 MiB spool threshold plus one 64 KiB chunk. Holding the body would cost
# 32 MiB, so this threshold separates the two by more than five times and does not depend on the machine.
PEAK_LIMIT = 6 << 20
SOURCE_ROOT = Path(__file__).resolve().parents[1] / "src"


def _peak_in_a_fresh_interpreter(script: str) -> int:
    """The peak traced memory the script reports, measured in an interpreter of its own.

    tracemalloc counts every thread in the process, and this suite leaves background work behind: the engine's run watcher
    keeps polling a database, and a poll that fails builds a SQLAlchemy exception with a full stack in it. Measured in the
    test process, a 32 MiB spool that peaked at 1.3 MiB on a quiet machine was reported at 9.1 MiB on a CI runner for that
    reason alone. A child interpreter has none of that history, so the bound below still separates spooling from holding
    the body, and it does so for a reason that is about the code rather than about what else the process was doing.
    """
    child_env = dict(os.environ)
    child_env["PYTHONPATH"] = os.pathsep.join([str(SOURCE_ROOT), child_env.get("PYTHONPATH", "")]).rstrip(os.pathsep)
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, env=child_env, timeout=120)
    assert done.returncode == 0, done.stderr
    return int(done.stdout.strip().splitlines()[-1])


async def _chunks(total: int, chunk: int, byte: bytes = b"z") -> AsyncIterator[bytes]:
    block = byte * chunk
    sent = 0
    while sent < total:
        yield block
        sent += len(block)


def test_a_32_mib_body_is_spooled_not_held_in_memory() -> None:
    peak = _peak_in_a_fresh_interpreter(_spool_peak_script())
    assert peak < PEAK_LIMIT, f"a {BODY >> 20} MiB body peaked at {peak / (1 << 20):.1f} MiB of traced memory"


def test_the_spool_rolls_over_to_a_file_rather_than_staying_in_memory() -> None:
    """The property the peak measures, stated directly: past the threshold the body is a file on disk."""
    async def read() -> None:
        body = await spool_body(_chunks(BODY, CHUNK), BODY)
        try:
            assert body.size == BODY
            assert body.digest == hashlib.sha256(b"z" * BODY).hexdigest()
            # _rolled is the flag SpooledTemporaryFile keeps for itself; fileno() would roll the spool over as a side
            # effect of asking, so it cannot be the evidence that it already had.
            assert body.file._rolled is True
        finally:
            body.file.close()

    asyncio.run(read())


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
    # The stream is the caller's, and the store does not close it: the test closes it, or the interpreter reports the
    # handle at collection as a leak.
    with source.open("rb") as stream:
        stored = store.put_stream(key, stream)
    peak = _peak_in_a_fresh_interpreter(_store_peak_script(key, str(tmp_path)))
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


def _spool_peak_script() -> str:
    return f"""
import asyncio, tracemalloc
from tracex.modules.ingestion.spool import spool_body
BODY = {BODY}
CHUNK = {CHUNK}

async def gen():
    block = b"z" * CHUNK
    sent = 0
    while sent < BODY:
        yield block
        sent += len(block)

async def main():
    tracemalloc.start()
    body = await spool_body(gen(), BODY)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    body.file.close()
    return peak

print(asyncio.run(main()))
"""


def _store_peak_script(key: str, root: str) -> str:
    return f"""
import tracemalloc
from pathlib import Path
from tracex.infrastructure.storage.objects import LocalObjectStore
BODY = {BODY}
CHUNK = {CHUNK}
root = Path({root!r})
source = root / "archive.zip"
store = LocalObjectStore(root / "store")
key = {key!r}
tracemalloc.start()
stored = store.put_stream(key, source.open("rb"))
peak = tracemalloc.get_traced_memory()[1]
tracemalloc.stop()
assert stored.size == BODY
print(peak)
"""
