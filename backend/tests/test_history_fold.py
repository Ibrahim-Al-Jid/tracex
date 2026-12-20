"""The previous-run state per finding is the latest one, chosen by the database (IMP-29).

The query returned every occurrence of every earlier finished run for the asset, ordered the lot, and folded it to one
row per fingerprint in Python, then asked for one evidence row per fingerprint. Publication paid that on every scan and
the cost grew with the asset's history. `DISTINCT ON` answers it in one pass with the same three keys in the same
direction, so the run that counts as previous is the one it always was.
"""

from __future__ import annotations

import json

from sqlalchemy import text

from helpers import make_world
from tracex.modules.findings import lifecycle

DIGEST = "a" * 64


def _completed_run(engine, world, ended: str) -> str:  # type: ignore[no-untyped-def]
    with engine.begin() as c:
        attempt = c.execute(text("SELECT coalesce(max(attempt), 0) + 1 FROM review_runs WHERE project_id=:p"),
                            {"p": world["project_id"]}).scalar_one()
        run = c.execute(text("INSERT INTO review_runs(project_id,review_id,attempt,state,ended_at) "
                             "VALUES (:p,:rev,:at,'completed',:e) RETURNING id"),
                        {"p": world["project_id"], "rev": world["review_id"], "at": attempt, "e": ended}).scalar_one()
        scope = c.execute(text("INSERT INTO run_scopes(project_id,run_id,asset_id) VALUES (:p,:r,:a) RETURNING id"),
                          {"p": world["project_id"], "r": run, "a": world["asset_id"]}).scalar_one()
    return run, scope


def _occurrence(conn, world, run, scope, finding, state: str, path: str):  # type: ignore[no-untyped-def]
    occ = conn.execute(text("INSERT INTO finding_occurrences(project_id,run_id,scope_id,finding_id,validation_state,"
                            "observation_state) VALUES (:p,:r,:s,:f,'validated',:o) RETURNING id"),
                       {"p": world["project_id"], "r": run, "s": scope, "f": finding, "o": state}).scalar_one()
    evidence = conn.execute(text("INSERT INTO evidence(project_id,run_id,scope_id,artifact_version_id,locator,"
                                 "content_digest,provenance,source_kind) VALUES (:p,:r,:s,:v,:loc,:d,'{}','tool') "
                                 "RETURNING id"),
                            {"p": world["project_id"], "r": run, "s": scope, "v": world["artifact_version_id"],
                             "loc": json.dumps({"path": path}), "d": DIGEST}).scalar_one()
    conn.execute(text("INSERT INTO finding_evidence(project_id,run_id,occurrence_id,evidence_id,relation) "
                      "VALUES (:p,:r,:o,:e,'supports')"),
                 {"p": world["project_id"], "r": run, "o": occ, "e": evidence})


def test_the_latest_recorded_state_wins_and_its_path_is_resolved(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine, with_artifact_version=True)
    with engine.begin() as c:
        finding = c.execute(text("INSERT INTO findings(project_id,fingerprint_version,fingerprint,weakness_id) "
                                 "VALUES (:p,2,:fp,'WK-001') RETURNING id"),
                            {"p": world["project_id"], "fp": "f" * 64}).scalar_one()
    old_run, old_scope = _completed_run(engine, world, "2025-12-01T10:00:00Z")
    new_run, new_scope = _completed_run(engine, world, "2025-12-02T10:00:00Z")
    with engine.begin() as c:
        _occurrence(c, world, old_run, old_scope, finding, "observed", "src/old.js")
        _occurrence(c, world, new_run, new_scope, finding, "not_observed", "src/new.js")
    with engine.connect() as c:
        history, last_run = lifecycle.load_history(c, world["project_id"], world["asset_id"], world["run_id"])
    entry = history["f" * 64]
    assert entry.state == "not_observed" and entry.validation_state == "validated"
    # A state that is not observed carries no path: the file was not read, and a path would invite a guess.
    assert entry.path is None
    assert last_run == new_run


def test_an_observed_latest_state_carries_the_path_its_evidence_names(engine) -> None:  # type: ignore[no-untyped-def]
    world = make_world(engine, with_artifact_version=True)
    with engine.begin() as c:
        finding = c.execute(text("INSERT INTO findings(project_id,fingerprint_version,fingerprint,weakness_id) "
                                 "VALUES (:p,2,:fp,'WK-001') RETURNING id"),
                            {"p": world["project_id"], "fp": "e" * 64}).scalar_one()
    run, scope = _completed_run(engine, world, "2025-12-01T10:00:00Z")
    with engine.begin() as c:
        _occurrence(c, world, run, scope, finding, "observed", "src/app.js")
    with engine.connect() as c:
        history, _ = lifecycle.load_history(c, world["project_id"], world["asset_id"], world["run_id"])
    assert history["e" * 64].path == "src/app.js"
    assert lifecycle.decide_missing(history["e" * 64], {"src/app.js"}, {"WK-001"}) == ("not_observed", None)
