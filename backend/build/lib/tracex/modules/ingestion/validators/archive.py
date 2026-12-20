"""ZIP validation (Blueprint 06 'Runtime and ingestion policy'). Never executes archive content.

Rejects: absolute or escaping paths, NUL/backslash tricks, symlinks and special entries, encrypted
entries, duplicate (case-folded) paths, too many entries, oversized compressed or expanded content,
excessive compression ratio. Declared sizes are not trusted: content is streamed with a hard cap.

Every entry is read one ``STREAM_CHUNK`` at a time and never more than the room left under the expanded cap, so the
memory one validation costs is one chunk whatever an entry declares or actually expands to. An entry that grows past
the cap is refused while it is being read, not after it has been held.
"""

from __future__ import annotations

import io
import stat
import zipfile
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from tracex.core.limits import Limits

# The chunk every entry is read in. One megabyte keeps the decompressor's work and the cap arithmetic cheap while
# staying far below any entry the limits allow, so a large entry costs one chunk of memory rather than its size.
STREAM_CHUNK = 1 << 20

ARCHIVE_SUFFIXES = (".zip", ".tar", ".gz", ".tgz", ".7z", ".rar", ".jar", ".war")


class ArchiveRejected(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail


@dataclass
class ArchiveEntry:
    path: str
    size: int
    raw_name: str = ""


@dataclass
class ValidatedArchive:
    entries: list[ArchiveEntry] = field(default_factory=list)
    nested_archives: list[str] = field(default_factory=list)  # kept as opaque files, never opened
    expanded_bytes: int = 0


# Rejections that are a size limit rather than a content problem. They answer 413 like the same limit does at intent
# creation, and the rest answer 422 with the archive code the status vocabulary already uses.
SIZE_LIMIT_CODES = frozenset({"compressed_too_large", "expanded_too_large", "too_many_entries", "compression_ratio"})


def _safe_path(name: str) -> str:
    if not name or "\x00" in name or "\\" in name:
        raise ArchiveRejected("unsafe_path", "empty, NUL or backslash")
    if name.startswith("/") or (len(name) > 1 and name[1] == ":"):
        raise ArchiveRejected("unsafe_path", "absolute path")
    parts = PurePosixPath(name).parts
    if any(p in ("..", "") for p in parts) or name.startswith("~"):
        raise ArchiveRejected("unsafe_path", "path traversal")
    return str(PurePosixPath(*parts))


def validate_zip(data: bytes, limits: Limits) -> ValidatedArchive:
    if len(data) > limits.zip_max_compressed_bytes:
        raise ArchiveRejected("compressed_too_large")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ArchiveRejected("not_a_zip") from exc
    infos = zf.infolist()
    if len(infos) > limits.zip_max_entries:
        raise ArchiveRejected("too_many_entries")
    result = ValidatedArchive()
    seen: set[str] = set()
    declared_total = 0
    for info in infos:
        path = _safe_path(info.filename.rstrip("/")) if info.filename.rstrip("/") else _safe_path(info.filename)
        mode = (info.external_attr >> 16) & 0xFFFF
        if mode and stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR):
            raise ArchiveRejected("special_entry", "symlink, device or other special file")
        if info.flag_bits & 0x1:
            raise ArchiveRejected("encrypted_entry")
        if info.is_dir():
            continue
        key = path.casefold()
        if key in seen:
            raise ArchiveRejected("duplicate_path")
        seen.add(key)
        declared_total += info.file_size
        if declared_total > limits.zip_max_expanded_bytes:
            raise ArchiveRejected("expanded_too_large")
        if path.lower().endswith(ARCHIVE_SUFFIXES):
            result.nested_archives.append(path)
        result.entries.append(ArchiveEntry(path=path, size=info.file_size, raw_name=info.filename))
    # A path that is also a parent of another entry cannot be extracted: "a" and "a/b.js" in one archive is one name
    # that has to be both a file and a directory, and the extractor answered FileExistsError or IsADirectoryError in
    # the worker instead of a clean refusal here. Case-folded, like the duplicate check, because the extraction
    # happens on a case-insensitive filesystem for some deployments.
    ancestors: set[str] = set()
    for path in seen:
        ancestors.update(str(parent) for parent in PurePosixPath(path).parents)
    if seen & ancestors:
        raise ArchiveRejected("conflicting_path", "a path is also a parent of another entry")
    # Verify the declared sizes by really reading, a chunk at a time, with a hard cap (headers can lie). Each read
    # asks for one byte more than the room left under the cap, so it stops at the boundary: an entry that ends
    # exactly at the cap reads one byte, gets nothing, and passes; one that would grow past it is refused on that
    # byte. The comparison is against the cap and not against the room, because the room shrinks with every chunk.
    actual_total = 0
    for info in infos:
        if info.is_dir():
            continue
        with zf.open(info) as fh:
            entry_total = 0
            while True:
                room = limits.zip_max_expanded_bytes - actual_total - entry_total
                chunk = fh.read(min(STREAM_CHUNK, room + 1))
                if not chunk:
                    break
                entry_total += len(chunk)
                if actual_total + entry_total > limits.zip_max_expanded_bytes:
                    raise ArchiveRejected("expanded_too_large")
            if entry_total != info.file_size:
                raise ArchiveRejected("size_mismatch")
            actual_total += entry_total
    if len(data) and actual_total / max(len(data), 1) > limits.zip_max_compression_ratio:
        raise ArchiveRejected("compression_ratio")
    result.expanded_bytes = actual_total
    return result
