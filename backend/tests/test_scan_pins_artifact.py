"""The artifact version a review was created against is recorded, so a later upload cannot change what it scans.

A review used to analyse whatever version was newest when a worker claimed its job. Everything the product says about a
report ("this is what your code contains") depends on the version being fixed at the moment the user asked.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from helpers import make_world
from tracex.core.errors import Unprocessable
from tracex.core.limits import load_limits
from tracex.modules.reviews import service


class _Limiter:
    """The scan rate limiter, which this test is not about."""

    def check(self, action: str, key: str) -> None:
        return None


def _create(engine, world):  # type: ignore[no-untyped-def]
    # One active review per account: the world's own run is closed so this request is the only one open.
    with engine.begin() as c:
        c.execute(text("UPDATE review_runs SET state='completed', ended_at=now() WHERE id=:r"), {"r": world["run_id"]})
    with engine.begin() as c:
        return service.create(c, account_id=world["account_id"], project_id=world["project_id"],
                              asset_id=world["asset_id"], limits=load_limits(), limiter=_Limiter(),
                              digest="d", key=uuid.uuid4().hex)


def _upload_later(engine, world):  # type: ignore[no-untyped-def]
    """A second artifact version, dated after the first, as a second upload would be."""
    with engine.begin() as c:
        artifact = c.execute(text("SELECT id FROM artifacts WHERE asset_id=:a"),
                             {"a": world["asset_id"]}).scalar_one()
        return c.execute(
            text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes,created_at) "
                 "VALUES (:p,:a,'k','v2',:d,10,CAST(:t AS timestamptz)) RETURNING id"),
            {"p": world["project_id"], "a": artifact, "d": "c" * 64, "t": "2099-01-01T00:00:00Z"}).scalar_one()


def _pin(engine, review):  # type: ignore[no-untyped-def]
    with engine.begin() as c:
        return c.execute(
            text("SELECT sa.artifact_version_id, sa.role FROM scope_artifacts sa "
                 "JOIN review_runs rr ON rr.id=sa.run_id WHERE rr.review_id=:r"),
            {"r": review}).all()


def test_the_version_a_review_scans_is_recorded_when_the_review_is_created(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine, with_artifact_version=True)
    review = _create(engine, world)
    assert [(str(row.artifact_version_id), row.role) for row in _pin(engine, review)] == [
        (str(world["artifact_version_id"]), "source")]


def test_an_upload_after_the_request_does_not_move_the_pin(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine, with_artifact_version=True)
    review = _create(engine, world)
    later = _upload_later(engine, world)
    (pinned,) = _pin(engine, review)
    assert str(pinned.artifact_version_id) == str(world["artifact_version_id"])
    assert str(pinned.artifact_version_id) != str(later)


def test_the_run_reads_the_pinned_version_and_not_the_newest_one(engine) -> None:  # type: ignore[no-untyped-def]
    """What the worker analyses: the scope's pin, whatever has been uploaded since."""
    from tracex.modules.reviews import runs

    world = make_world(engine, with_artifact_version=True)
    review = _create(engine, world)
    _upload_later(engine, world)
    with engine.begin() as c:
        run_id = c.execute(text("SELECT id FROM review_runs WHERE review_id=:r"), {"r": review}).scalar_one()
        scope = runs.pinned_scope(c, run_id)
    assert str(scope.av_id) == str(world["artifact_version_id"])


def test_a_declared_intake_artifact_is_refused_before_a_slot_or_a_token_is_spent(engine) -> None:  # type: ignore[no-untyped-def]
    """An OpenAPI contract or a policy is not source: the request is refused, and neither quota moves.

    The refusal has to come before the rate limiter and the active-review count, or a request that cannot produce a
    review spends a scan token and holds a slot until the worker rejects the archive.
    """
    world = make_world(engine, with_artifact_version=True)
    with engine.begin() as c:
        c.execute(text("UPDATE review_runs SET state='completed', ended_at=now() WHERE id=:r"), {"r": world["run_id"]})
        c.execute(text("UPDATE artifacts SET kind='openapi' WHERE asset_id=:a"), {"a": world["asset_id"]})
    spent: list[tuple[str, str]] = []

    class _Counting:
        def check(self, action: str, key: str) -> None:
            spent.append((action, key))

    with pytest.raises(Unprocessable):
        with engine.begin() as c:
            service.create(c, account_id=world["account_id"], project_id=world["project_id"],
                           asset_id=world["asset_id"], limits=load_limits(), limiter=_Counting(),
                           digest="d", key=uuid.uuid4().hex)

    assert spent == [], "a refused request must not spend a rate-limit token"
    with engine.begin() as c:
        assert c.execute(text("SELECT count(*) FROM reviews WHERE project_id=:p"),
                         {"p": world["project_id"]}).scalar_one() == 1
        assert c.execute(text("SELECT count(*) FROM review_runs WHERE project_id=:p"),
                         {"p": world["project_id"]}).scalar_one() == 1
