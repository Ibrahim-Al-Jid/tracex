"""Spool an upload body while it is read, so the server never holds an archive in memory to accept it.

An upload arrives as a stream of chunks. Accumulating them with ``data += chunk`` copies the whole body again for
every chunk and keeps one full copy alive until the request ends: a 50 MiB archive costs gigabytes of copying and
50 MiB of memory for as long as the upload lasts, and every concurrent upload costs another 50 MiB. Here the chunks
are hashed as they arrive and written to a spool that stays in memory only up to a threshold and rolls over to a
temporary file past it, so a request holds the threshold plus one chunk whatever the archive size is.
"""

from __future__ import annotations

import hashlib
import tempfile
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import IO

from tracex.core.errors import PayloadTooLarge

# How much of a body is kept in memory before the spool moves to a temporary file. Small uploads never touch the disk;
# large ones cost one file each and no memory.
SPOOL_MEMORY_BYTES = 1 << 20


@dataclass
class SpooledBody:
    """A body read to a spool: the file to store from, its size, and the digest of what was read."""

    file: IO[bytes]
    size: int
    digest: str


async def spool_body(chunks: AsyncIterator[bytes], cap: int, *,
                     memory_bytes: int = SPOOL_MEMORY_BYTES) -> SpooledBody:
    """Read ``chunks`` into a spool, refusing as soon as the body passes ``cap`` bytes.

    The cap is checked before a chunk is written, so a body that declares less than it sends is refused without the
    extra bytes ever being stored, and the caller owns the returned file: closing it releases the spool.
    """
    digest = hashlib.sha256()
    size = 0
    # The caller owns the spool and closes it, so this is deliberately not a context manager here.
    spool = tempfile.SpooledTemporaryFile(max_size=memory_bytes)  # noqa: SIM115
    try:
        async for chunk in chunks:
            if size + len(chunk) > cap:
                raise PayloadTooLarge("Upload is larger than declared.")
            digest.update(chunk)
            spool.write(chunk)
            size += len(chunk)
    except BaseException:
        spool.close()
        raise
    spool.seek(0)
    return SpooledBody(spool, size, digest.hexdigest())
