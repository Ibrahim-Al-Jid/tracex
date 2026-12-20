"""What a normalized snapshot is: the tree a review reads, and one file in it.

They live in core because every layer names them and only one builds them: the ingestion package extracts the archive
and inventories it, the engine stores and reads it back, the deterministic plan walks it with no model, and the agents
scope what they send from it. A type four packages share belongs to none of them, and core is the leaf they all reach.

The extraction and the digest are not here: they are the ingestion package's own work over these shapes.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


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
