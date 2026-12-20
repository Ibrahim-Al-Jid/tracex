"""Store the code index's file rows for a snapshot.

Only ``indexed_files`` is persisted. The symbols and the edges the index builds are what the run's own analysis reads,
and no code path ever read them back out of the database, so they stay in memory for the run that built them instead of
being written twice and queried never. ``indexed_files`` is what the inventory route answers with.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import Connection, text

from tracex.modules.code_intelligence.model import CodeIndex


def _id(snapshot_id: Any, *parts: str) -> uuid.UUID:
    return uuid.uuid5(uuid.UUID(str(snapshot_id)), "\0".join(parts))


def persist_files(conn: Connection, project_id: Any, snapshot_id: Any, index: CodeIndex) -> None:
    """Write the snapshot's file rows. Row ids are derived from the snapshot and the path, so storing the same index
    twice for one snapshot is a conflict instead of a duplicate."""
    if not index.files:  # an empty sequence is deprecated by SQLAlchemy and, through the pipeline, failed the whole run
        return
    conn.execute(
        text("INSERT INTO indexed_files(id,project_id,snapshot_id,path,digest,language,parse_state) "
             "VALUES (:id,:p,:s,:path,:d,:l,:st)"),
        [{"id": _id(str(snapshot_id), "file", f.path), "p": str(project_id), "s": str(snapshot_id), "path": f.path,
          "d": f.digest, "l": f.language, "st": f.parse_state} for f in index.files])
