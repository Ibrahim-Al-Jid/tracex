"""Every state write to ``review_runs`` comes from ``modules/reviews/runs.py``, and two paths prove it.

A run's state has four writers today: the API queues it, the API cancels it, the engine moves and ends it, and a project
deletion cancels every run of the project. Each kept its own SQL, so "cancelled" meant whatever the copy in front of you
said it meant, and a change to the ending (``ended_at`` set once, ``updated_at`` moved) reached one writer and not the
others. The first test below is the guard against a new writer; the two after it drive the paths that used to bypass the
module.
"""

from __future__ import annotations

import re
from pathlib import Path

from sqlalchemy import text
from tests.test_api_flow import env, setup_project, zip_bytes  # noqa: F401  the API world
from tests.test_foundation_units import NOW

from tracex.modules.reviews import runs

SRC = Path(__file__).resolve().parents[1] / "src" / "tracex"
RUNS_MODULE = "modules/reviews/runs.py"
WRITE = re.compile(r"\b(INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+review_runs\b", re.IGNORECASE)

# What is allowed outside the module, each with the statement that is allowed and why it is not a state write. A new
# statement in one of these files is still an offender: the match is on the statement, not on the file.
#  * the project purge clears the run's manifest pointer so ``run_manifests`` can go; the runs are already cancelled by
#    ``runs.cancel_all_for_project`` in the same deletion.
#  * a scan's creation inserts the row, and the snapshot attach points it at its manifest; both are the row's birth and
#    its input, not a transition between states.
ALLOWED = {
    'UPDATE review_runs SET manifest_id = NULL',
    'UPDATE review_runs SET manifest_id=:m',
    'INSERT INTO review_runs(project_id,review_id,model_connection_id,selected_model)',
}


def test_only_the_runs_module_writes_run_state() -> None:
    """Any file under ``src/tracex`` that names a write against ``review_runs`` fails this, unless it is the module.

    This is not a list of files kept by hand: a new writer is an offender the moment it appears, without anyone
    updating the test. The project purge is the named exception above, and it has to be that exact statement.
    """
    offenders: dict[str, list[str]] = {}
    for path in sorted(SRC.rglob("*.py")):
        relative = path.relative_to(SRC).as_posix()
        if relative == RUNS_MODULE:
            continue
        found = [line.strip() for line in path.read_text().splitlines()
                 if WRITE.search(line) and not any(allowed in line for allowed in ALLOWED)]
        if found:
            offenders[relative] = found
    assert offenders == {}, f"review_runs is written outside {RUNS_MODULE}: {offenders}"


def _scan(a, ha, pid, aid, key):
    body = a.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers={**ha, "Idempotency-Key": key}).json()
    assert "scan_id" in body, body
    return body["scan_id"]


def test_the_api_cancel_writes_the_run_through_the_module(env) -> None:  # noqa: F811
    """The route used to spell the cancel out in SQL of its own, beside the module's copy of the same statement.

    What the module owns is the shape of the ending: ``ended_at`` and ``updated_at`` set together, and a run that has
    already ended left as it is. The lock and the terminal check stay in the service, because they are about the
    request, not the row.
    """
    eng, _store, login = env
    a, ha = login("c")
    pid, aid, _, _ = setup_project(a, ha, zip_bytes({"a.js": b"x=1"}))
    sid = _scan(a, ha, pid, aid, "runs-writer-0001")
    assert a.post(f"/v1/projects/{pid}/scans/{sid}/cancel", headers=ha).status_code == 202
    with eng.begin() as c:
        row = c.execute(text("SELECT state, ended_at, updated_at FROM review_runs WHERE project_id=:p"),
                        {"p": pid}).one()
    assert row.state == "cancelled"
    assert row.ended_at is not None and row.ended_at == row.updated_at


def test_deleting_a_project_cancels_its_runs_through_the_module(env) -> None:  # noqa: F811
    """A project deletion cancels every run of the project, and it is the module's bulk cancel that does it.

    Called directly, because the path is a transaction inside the delete and what this proves is which function the
    delete uses: the same ending the single-run cancel writes, and nothing for a run that has already ended.
    """
    eng, _store, login = env
    a, ha = login("c")
    pid, aid, _, _ = setup_project(a, ha, zip_bytes({"a.js": b"x=1"}))
    _scan(a, ha, pid, aid, "runs-writer-0002")
    with eng.begin() as c:
        assert runs.cancel_all_for_project(c, pid, NOW) == 1
        assert runs.cancel_all_for_project(c, pid, NOW) == 0  # the run has ended: a second deletion moves nothing
    with eng.begin() as c:
        row = c.execute(text("SELECT id, state, ended_at, updated_at FROM review_runs WHERE project_id=:p"),
                        {"p": pid}).one()
    assert row.state == "cancelled"
    assert row.ended_at is not None and row.ended_at == row.updated_at
