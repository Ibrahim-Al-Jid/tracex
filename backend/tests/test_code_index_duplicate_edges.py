"""A route with several unresolved handlers on one line must persist (a duplicate edge id used to fail the whole scan)."""
from __future__ import annotations

from alembic import command
from sqlalchemy import create_engine, text
from tests.conftest import alembic_config
from tests.helpers import make_world
from tests.test_code_index import MAX, _snapshot

from tracex.modules.code_intelligence.indexer import index_snapshot
from tracex.modules.code_intelligence.persist import persist_index

APP = (
    "const express = require('express');\n"
    "const router = express.Router();\n"
    "router.get('/x', mw, handler);\n"
    "module.exports = router;\n"
)


def test_a_route_with_two_unresolved_handlers_persists_and_stores_the_identical_edge_once(fresh_db_url, tmp_path):
    (tmp_path / "routes.js").write_text(APP)
    index = index_snapshot(_snapshot(tmp_path), MAX)
    keys = [(e.source, e.relation, e.target or "", e.line, e.reason or "") for e in index.edges]
    handled = [k for k in keys if k[1] == "handled_by"]
    # The real shape: the indexer emits the same handled_by edge twice for `router.get('/x', mw, handler)`.
    assert len(handled) == 2 and handled[0] == handled[1]

    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url)
    w = make_world(eng)
    with eng.begin() as c:
        art = c.execute(text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,'zip','x') RETURNING id"),
                        {"p": w["project_id"], "a": w["asset_id"]}).scalar_one()
        av = c.execute(text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
                            "VALUES (:p,:a,'k','v',:dg,1) RETURNING id"), {"p": w["project_id"], "a": art, "dg": "0" * 64}).scalar_one()
        snap = c.execute(text("INSERT INTO source_snapshots(project_id,artifact_version_id,normalized_digest) "
                              "VALUES (:p,:a,'1' || repeat('0', 63)) RETURNING id"), {"p": w["project_id"], "a": av}).scalar_one()
        persist_index(c, w["project_id"], snap, index)  # raised UniqueViolation (pk_code_edges) before the fix
    with eng.connect() as c:
        stored = c.execute(text("SELECT count(*) FROM code_edges WHERE relation='handled_by'")).scalar_one()
        assert stored == 1
        assert c.execute(text("SELECT count(*) FROM code_edges")).scalar_one() == len(set(keys))
