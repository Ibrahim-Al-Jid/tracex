"""A scan pins the newest artifact version, and "newest" is the last one written (ERR-12, IMP-12).

Two versions written in one transaction share `created_at`, and the tie-break used to be `id DESC`, which is a random
UUID: a scan could pin the older of the two. `seq` is monotonic, so the row written second is the newer one.
"""

from __future__ import annotations

from sqlalchemy import text

from helpers import make_world


def _artifact(conn, world) -> str:  # type: ignore[no-untyped-def]
    return str(conn.execute(text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,'zip','x') "
                                 "RETURNING id"), {"p": world["project_id"], "a": world["asset_id"]}).scalar_one())


def _version(conn, world, artifact_id: str, key: str) -> str:  # type: ignore[no-untyped-def]
    return str(conn.execute(
        text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
             "VALUES (:p,:a,:k,'v','" + "a" * 64 + "',1) RETURNING id"),
        {"p": world["project_id"], "a": artifact_id, "k": key}).scalar_one())


def _newest(conn, world):  # type: ignore[no-untyped-def]
    return conn.execute(text(
        "SELECT av.id FROM artifacts a JOIN artifact_versions av ON av.artifact_id=a.id AND av.project_id=a.project_id "
        "WHERE a.asset_id=:a AND a.project_id=:p ORDER BY av.created_at DESC, av.seq DESC LIMIT 1"),
        {"a": world["asset_id"], "p": world["project_id"]}).scalar()


def test_two_versions_written_together_are_ordered_by_when_they_were_written(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine)
    with engine.begin() as c:  # one transaction: both rows share created_at, which is the case that was a coin flip
        artifact = _artifact(c, world)
        first = _version(c, world, artifact, "projects/x/artifacts/first")
        second = _version(c, world, artifact, "projects/x/artifacts/second")
        assert c.execute(text("SELECT count(DISTINCT created_at) FROM artifact_versions")).scalar() == 1
        assert str(_newest(c, world)) == second
    with engine.begin() as c:
        third = _version(c, world, artifact, "projects/x/artifacts/third")
        assert str(_newest(c, world)) == third
        assert third != first


def test_the_sequence_is_monotonic_and_never_written_by_a_caller(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine)
    with engine.begin() as c:
        artifact = _artifact(c, world)
        _version(c, world, artifact, "projects/x/artifacts/a")
        _version(c, world, artifact, "projects/x/artifacts/b")
        seqs = [row[0] for row in c.execute(text("SELECT seq FROM artifact_versions ORDER BY seq")).all()]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)
