"""Stage ``ingest``: the run's pinned scope, its snapshot, the code index and the scan plan.

Everything here is either a read of what the run pinned or a rebuild of what can be rebuilt in memory: the artifact is
fetched and proved against the digest the scope recorded, extracted, indexed and planned. A resumed attempt rebuilds all
of it instead of storing working state, so nothing in this stage survives between attempts (Blueprint 04).
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from tracex.core.limits import Limits
from tracex.core.snapshot import Snapshot
from tracex.deterministic.catalog import Registry
from tracex.deterministic.dispatch.failure import ToolFailure
from tracex.deterministic.plan import ScanPlan, plan_scan
from tracex.infrastructure.storage.objects import ObjectStore, ObjectUnavailable
from tracex.modules.code_intelligence.indexer import index_snapshot
from tracex.modules.code_intelligence.model import CodeIndex
from tracex.modules.ingestion.snapshot import extract_zip


def load_snapshot(store: ObjectStore, scope: Any, limits: Limits, workdir: Path) -> Snapshot:
    """Fetch the pinned artifact, prove it against the digest the scope recorded, and extract it under ``workdir``.

    The digest is checked here rather than trusted from the row: the bytes publication proves a code block against are
    the bytes this run read, and an artifact that no longer hashes to what the scope pinned is a failure of the run.
    """
    try:
        data = store.get(scope.object_key, scope.object_version)
    except ObjectUnavailable as exc:
        # The store could not answer. That is not a run that broke and not an artifact that changed: the bytes are
        # where the scope says they are, so the run carries a named, retryable reason instead of internal_error.
        raise ToolFailure("object_store_unavailable", detail="the object store could not be read") from exc
    if hashlib.sha256(data).hexdigest() != scope.digest:
        raise ToolFailure("artifact_digest_mismatch")
    return extract_zip(data, workdir / "src", limits)


def build_index(snap: Snapshot, limits: Limits) -> CodeIndex:
    """The code index of the snapshot. It reads text only and executes nothing."""
    return index_snapshot(snap, limits.code_index_max_file_bytes)


def build_plan(reg: Registry, snap: Snapshot, index: CodeIndex) -> ScanPlan:
    """What the registry says should run over these files, given the imports the index resolved."""
    return plan_scan(reg, snap.files, snap.root, {str(m["specifier"]) for m in index.external_modules})
