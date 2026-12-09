"""Stage ``ingest``: the run's pinned scope, its snapshot, the code index and the scan plan.

Everything here is either a read of what the run pinned or a rebuild of what can be rebuilt in memory: the artifact is
fetched and proved against the digest the scope recorded, extracted, indexed and planned. A resumed attempt rebuilds all
of it instead of storing working state, so nothing in this stage survives between attempts (Blueprint 04).
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, text

from tracex.core.limits import Limits
from tracex.deterministic.catalog import Registry
from tracex.deterministic.dispatch.failure import ToolFailure
from tracex.deterministic.plan import ScanPlan, plan_scan
from tracex.infrastructure.storage.objects import ObjectStore
from tracex.modules.code_intelligence.indexer import index_snapshot
from tracex.modules.code_intelligence.model import CodeIndex
from tracex.modules.ingestion.snapshot import Snapshot, extract_zip


def scope(c: Connection, run_id: Any) -> Any:
    """The run's pinned scope and artifact version: the newest artifact version that scope names."""
    return c.execute(
        text("SELECT s.id AS scope_id, s.asset_id, av.id AS av_id, av.object_key, av.object_version, av.digest "
             "FROM run_scopes s JOIN artifacts a ON a.asset_id=s.asset_id AND a.project_id=s.project_id "
             "JOIN artifact_versions av ON av.artifact_id=a.id AND av.project_id=a.project_id "
             "WHERE s.run_id=:r ORDER BY av.created_at DESC LIMIT 1"),
        {"r": run_id},
    ).one()


def started_at(c: Connection, run_id: Any) -> datetime | None:
    """When the run first started. A resumed attempt inherits the time already spent: one review, one wall clock."""
    started: datetime | None = c.execute(text("SELECT started_at FROM review_runs WHERE id=:r"),
                                         {"r": run_id}).scalar_one()
    return started


def load_snapshot(store: ObjectStore, scope: Any, limits: Limits, workdir: Path) -> Snapshot:
    """Fetch the pinned artifact, prove it against the digest the scope recorded, and extract it under ``workdir``.

    The digest is checked here rather than trusted from the row: the bytes publication proves a code block against are
    the bytes this run read, and an artifact that no longer hashes to what the scope pinned is a failure of the run.
    """
    data = store.get(scope.object_key, scope.object_version)
    if hashlib.sha256(data).hexdigest() != scope.digest:
        raise ToolFailure("artifact_digest_mismatch")
    return extract_zip(data, workdir / "src", limits)


def build_index(snap: Snapshot, limits: Limits) -> CodeIndex:
    """The code index of the snapshot. It reads text only and executes nothing."""
    return index_snapshot(snap, limits.code_index_max_file_bytes)


def build_plan(reg: Registry, snap: Snapshot, index: CodeIndex) -> ScanPlan:
    """What the registry says should run over these files, given the imports the index resolved."""
    return plan_scan(reg, snap.files, snap.root, {str(m["specifier"]) for m in index.external_modules})
