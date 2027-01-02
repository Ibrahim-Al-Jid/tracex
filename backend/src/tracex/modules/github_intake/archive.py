"""Turn a GitHub archive into the same ZIP an upload would have been.

GitHub wraps an archive's files in one top-level directory named after the repository and the commit
(``owner-repo-<sha>/``). A ZIP a user uploads has no such wrapper. Parity (Blueprint 08 G1) means the same files give
the same snapshot, so the wrapper is removed and the entries are written in a fixed order with a fixed timestamp: the
bytes depend only on the paths and contents, not on who built the archive or when.

The input is checked with ``validate_zip`` first (unsafe paths, links, special entries, size and ratio limits), and the
output is checked again by the caller on the way in, exactly like an upload.
"""

from __future__ import annotations

import io
import shutil
import zipfile

from tracex.core.limits import Limits
from tracex.modules.ingestion.validators.archive import STREAM_CHUNK, ArchiveRejected, validate_zip

FIXED_TIME = (1980, 1, 1, 0, 0, 0)


def unwrap_and_normalise(data: bytes, limits: Limits) -> bytes:
    archive = validate_zip(data, limits)
    if not archive.entries:
        raise ArchiveRejected("empty_archive")
    tops = {entry.path.split("/", 1)[0] for entry in archive.entries}
    wrapped = len(tops) == 1 and all("/" in entry.path for entry in archive.entries)
    out = io.BytesIO()
    with zipfile.ZipFile(data_io(data)) as source, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        for entry in sorted(archive.entries, key=lambda e: e.path):
            path = entry.path.split("/", 1)[1] if wrapped else entry.path
            info = zipfile.ZipInfo(path, FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            info.file_size = entry.size
            with source.open(entry.raw_name) as reader, target.open(info, "w") as writer:
                shutil.copyfileobj(reader, writer, length=STREAM_CHUNK)
    return out.getvalue()


def data_io(data: bytes) -> io.BytesIO:
    return io.BytesIO(data)
