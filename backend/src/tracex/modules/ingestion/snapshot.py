"""Normalized snapshot: safe extraction, inventory and a content-addressed digest.

The digest covers sorted ``path\\0sha256`` lines, so equivalent content from a ZIP and (later) from a
pinned GitHub commit yields the same ``normalized_digest`` (Blueprint 08 G1 parity).
"""

from __future__ import annotations

import hashlib
import io
import zipfile
from dataclasses import dataclass
from pathlib import Path

from tracex.core.limits import Limits
from tracex.modules.ingestion.validators.archive import ValidatedArchive, validate_zip

LANGUAGES = {".js": "javascript", ".mjs": "javascript", ".cjs": "javascript", ".jsx": "javascript",
             ".ts": "typescript", ".tsx": "typescript", ".json": "json"}


@dataclass(frozen=True)
class SnapshotFile:
    path: str
    digest: str
    size: int
    language: str | None


@dataclass(frozen=True)
class Snapshot:
    root: Path
    normalized_digest: str
    files: list[SnapshotFile]
    exclusions: list[dict[str, str]]


def snapshot_digest(files: list[SnapshotFile]) -> str:
    h = hashlib.sha256()
    for f in sorted(files, key=lambda x: x.path):
        h.update(f.path.encode() + b"\0" + f.digest.encode() + b"\n")
    return h.hexdigest()


def extract_zip(data: bytes, dest: Path, limits: Limits) -> Snapshot:
    archive: ValidatedArchive = validate_zip(data, limits)
    dest.mkdir(parents=True, exist_ok=True)
    root = dest.resolve()
    files: list[SnapshotFile] = []
    exclusions = [{"path": p, "reason": "nested_archive_not_opened"} for p in archive.nested_archives]
    nested = set(archive.nested_archives)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for entry in archive.entries:
            if entry.path in nested:
                continue
            target = (root / entry.path).resolve()
            if root not in target.parents:
                raise AssertionError("validated path escaped the snapshot root")  # defence in depth
            target.parent.mkdir(parents=True, exist_ok=True)
            content = zf.read(entry.raw_name)
            target.write_bytes(content)
            files.append(SnapshotFile(entry.path, hashlib.sha256(content).hexdigest(), len(content),
                                      LANGUAGES.get(Path(entry.path).suffix.lower())))
    return Snapshot(root=root, normalized_digest=snapshot_digest(files), files=files, exclusions=exclusions)
