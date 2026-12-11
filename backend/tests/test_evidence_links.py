"""The observation-to-evidence link is written at publish, so a disputed finding can be traced across reviews.

The report body carries the link for the review that produced it. `evidence_links` is the same relation as a row, which
is what makes the question "what did we publish from this observation" answerable later, for a finding someone
disputes months after the report was read.
"""

from __future__ import annotations

import json

from sqlalchemy import text

from tracex.modules.findings import service


def _observation(conn, project_id, run_id, scope_id):  # type: ignore[no-untyped-def]
    return conn.execute(
        text("INSERT INTO observations(project_id,run_id,scope_id,tool_run_id,kind,rule_id,locator,normalized_payload) "
             "VALUES (:p,:r,:s,NULL,'rule_match','tracex.wk-001.x',CAST(:loc AS jsonb),CAST('{}' AS jsonb)) RETURNING id"),
        {"p": project_id, "r": run_id, "s": scope_id, "loc": json.dumps({"path": "app.js", "line": 3})}).scalar_one()


def _evidence(conn, project_id, run_id, scope_id, av_id):  # type: ignore[no-untyped-def]
    return service.add_evidence(conn, project_id=project_id, run_id=run_id, scope_id=scope_id, artifact_version_id=av_id,
                                locator={"path": "app.js", "line": 3}, content_digest="b" * 64,
                                provenance={"rule_id": "tracex.wk-001.x"}, source_kind="tool_observation")


def test_an_evidence_row_is_linked_to_the_observation_it_came_from(engine, tmp_path) -> None:  # type: ignore[no-untyped-def]
    from helpers import make_world

    world = make_world(engine, with_artifact_version=True)
    with engine.begin() as conn:
        obs = _observation(conn, world["project_id"], world["run_id"], world["scope_id"])
        ev = _evidence(conn, world["project_id"], world["run_id"], world["scope_id"], world["artifact_version_id"])
        service.link_evidence(conn, project_id=world["project_id"], run_id=world["run_id"],
                              observation_id=obs, evidence_id=ev)
        row = conn.execute(text("SELECT observation_id, evidence_id, relation FROM evidence_links")).one()
    assert (row.observation_id, row.evidence_id, row.relation) == (obs, ev, service.PROVES_RELATION)


def test_linking_the_same_pair_twice_leaves_one_row(engine, tmp_path) -> None:  # type: ignore[no-untyped-def]
    """A resumed attempt republishes; the link is a statement about the pair, not a count of publishes."""
    from helpers import make_world

    world = make_world(engine, with_artifact_version=True)
    with engine.begin() as conn:
        obs = _observation(conn, world["project_id"], world["run_id"], world["scope_id"])
        ev = _evidence(conn, world["project_id"], world["run_id"], world["scope_id"], world["artifact_version_id"])
        for _ in range(2):
            service.link_evidence(conn, project_id=world["project_id"], run_id=world["run_id"],
                                  observation_id=obs, evidence_id=ev)
        assert conn.execute(text("SELECT count(*) FROM evidence_links")).scalar_one() == 1
