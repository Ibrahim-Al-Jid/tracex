"""Cancelling a scan cancels its job in the same transaction, so no claim is spent on it.

The cancel wrote the run and its stages and left the job row alone. A queued job therefore stayed claimable: a worker
claimed it, read a cancelled run and threw the claim away, and the cancel cost a claim that another scan could have
used. A job a worker already held was worse than wasted: the worker finished it, and the two writers - the cancel and the
worker's own ending - could disagree about the state the row ends in.
"""

from __future__ import annotations

from sqlalchemy import text
from tests.test_api_flow import env, setup_project, zip_bytes  # noqa: F401  the API world
from tests.test_foundation_units import NOW

from tracex.infrastructure.jobs import leases


def _scan(a, ha, pid, aid, key):
    body = a.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid}, headers={**ha, "Idempotency-Key": key}).json()
    assert "scan_id" in body, body
    return body["scan_id"]


def test_a_cancelled_queued_scan_leaves_no_claimable_job(env) -> None:  # noqa: F811
    """The row is cancelled with the run, so `claim_next` finds nothing and no worker is handed the scan.

    Mutation: drop the `leases.cancel_for_run` call from `reviews.service.cancel`: the job stays `queued`, and the claim
    below hands back a job for a scan that is already cancelled.
    """
    eng, _store, login = env
    a, ha = login("c")
    pid, aid, _, _ = setup_project(a, ha, zip_bytes({"a.js": b"x=1"}))
    sid = _scan(a, ha, pid, aid, "cancel-job-0001")
    assert a.post(f"/v1/projects/{pid}/scans/{sid}/cancel", headers=ha).status_code == 202

    with eng.begin() as c:
        states = c.execute(text("SELECT state, lease_until FROM jobs WHERE project_id=:p"), {"p": pid}).all()
        assert [s.state for s in states] == ["cancelled"], states
        assert states[0].lease_until is None
        assert leases.claim_next(c, "w1", NOW, 60) is None


def test_a_worker_that_held_the_lease_cannot_write_the_ending_again(env) -> None:  # noqa: F811
    """The cancel wins: the worker's own `finish` is refused, so the row keeps the ending the cancel wrote.

    Mutation: drop the `leases.cancel_for_run` call: the job is still `leased`, `finish` succeeds, and the row ends in
    whatever state the worker decided after the owner cancelled.
    """
    eng, _store, login = env
    a, ha = login("c")
    pid, aid, _, _ = setup_project(a, ha, zip_bytes({"a.js": b"x=1"}))
    sid = _scan(a, ha, pid, aid, "cancel-job-0002")
    with eng.begin() as c:
        job = leases.claim_next(c, "w1", NOW, 60)
    assert isinstance(job, leases.ClaimedJob)

    assert a.post(f"/v1/projects/{pid}/scans/{sid}/cancel", headers=ha).status_code == 202

    with eng.begin() as c:
        try:
            leases.finish(c, job, "succeeded")
        except leases.StaleLease:
            pass
        else:  # pragma: no cover - the assertion below says what went wrong
            raise AssertionError("a cancelled job accepted the worker's ending")
    with eng.connect() as c:
        row = c.execute(text("SELECT state, lease_until FROM jobs WHERE project_id=:p"), {"p": pid}).one()
        run = c.execute(text("SELECT state FROM review_runs WHERE project_id=:p"), {"p": pid}).scalar_one()
    assert (row.state, row.lease_until) == ("cancelled", None)
    assert run == "cancelled"
