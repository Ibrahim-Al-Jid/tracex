"""The status of a finished review names the snapshot it published against.

The run records that snapshot on its scope when it publishes, and nothing read it: a client asking what a review had
scanned had to fetch and parse the whole report body to find the digest the body carries.
"""

from __future__ import annotations

import uuid

from sqlalchemy import text

from helpers import make_world
from tracex.modules.reviews import service

DIGEST = "a" * 64


def _publish_a_snapshot(engine, world):  # type: ignore[no-untyped-def]
    with engine.begin() as c:
        snapshot = c.execute(
            text("INSERT INTO source_snapshots(project_id,artifact_version_id,normalized_digest) "
                 "VALUES (:p,:a,:d) RETURNING id"),
            {"p": world["project_id"], "a": world["artifact_version_id"], "d": DIGEST}).scalar_one()
        c.execute(text("UPDATE run_scopes SET snapshot_id=:s WHERE id=:sc"),
                  {"s": snapshot, "sc": world["scope_id"]})


def _status(engine, world):  # type: ignore[no-untyped-def]
    with engine.begin() as c:
        scan = service.find_scan(c, world["project_id"], str(world["review_id"]))
        return service.status(c, project_id=world["project_id"], scan=scan,
                              audit_denied=lambda *a, **k: None, actor_id=world["account_id"])


def test_a_running_review_names_no_snapshot(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine, with_artifact_version=True)
    assert _status(engine, world).snapshot_digest is None


def test_a_published_review_names_the_snapshot_it_ran_against(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine, with_artifact_version=True)
    _publish_a_snapshot(engine, world)
    assert _status(engine, world).snapshot_digest == DIGEST
