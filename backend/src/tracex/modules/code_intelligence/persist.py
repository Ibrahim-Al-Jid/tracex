"""Store a code index in the snapshot-scoped tables (indexed_files, indexed_symbols, code_edges).

Row ids are derived from the snapshot id and the symbol key, so storing the same index twice for one
snapshot is a conflict instead of a duplicate, and the same snapshot always yields the same ids.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import Connection, text

from tracex.modules.code_intelligence.model import CodeIndex


def _id(snapshot_id: Any, *parts: str) -> uuid.UUID:
    return uuid.uuid5(uuid.UUID(str(snapshot_id)), "\0".join(parts))


def persist_index(conn: Connection, project_id: Any, snapshot_id: Any, index: CodeIndex) -> None:
    p, s = str(project_id), str(snapshot_id)
    file_ids = {f.path: _id(s, "file", f.path) for f in index.files}
    if index.files:  # an empty sequence is deprecated by SQLAlchemy and, through the pipeline, failed the whole run
        conn.execute(
            text("INSERT INTO indexed_files(id,project_id,snapshot_id,path,digest,language,parse_state) "
                 "VALUES (:id,:p,:s,:path,:d,:l,:st)"),
            [{"id": file_ids[f.path], "p": p, "s": s, "path": f.path, "d": f.digest, "l": f.language,
              "st": f.parse_state} for f in index.files])
    sym_ids = {sym.key: _id(s, "symbol", sym.key) for sym in index.symbols}
    if index.symbols:
        conn.execute(
            text("INSERT INTO indexed_symbols(id,project_id,snapshot_id,file_id,name,kind,span) "
                 "VALUES (:id,:p,:s,:f,:n,:k,CAST(:span AS jsonb))"),
            [{"id": sym_ids[sym.key], "p": p, "s": s, "f": file_ids[sym.path], "n": sym.name, "k": sym.kind,
              "span": json.dumps({**sym.span(), "exported": sym.exported}, sort_keys=True)} for sym in index.symbols])
    if index.edges:
        conn.execute(
            text("INSERT INTO code_edges(id,project_id,snapshot_id,source_id,target_id,relation,resolution_state) "
                 "VALUES (:id,:p,:s,:src,:tgt,:rel,:st)"),
            # One row per edge id. The id is derived from source, relation, target, line and reason, so a route with several
            # unresolved handlers on one line yields identical edges; inserting them all hit pk_code_edges and failed the scan.
            list({row["id"]: row for row in (
                {"id": _id(s, "edge", e.source, e.relation, e.target or "", str(e.line), e.reason or ""), "p": p, "s": s,
                 "src": sym_ids[e.source], "tgt": sym_ids[e.target] if e.target else None, "rel": e.relation, "st": e.state}
                for e in index.edges)}.values()))
