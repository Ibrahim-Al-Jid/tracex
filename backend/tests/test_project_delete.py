"""The project delete is one transaction in one order.

``modules/projects/service.py:delete`` revokes access, stops the queued work and writes the audit entry. Split any of
those into its own transaction and a delete can half-happen: a project nobody can see with a job still running, or a
project that is gone with no record of who removed it. This test breaks the audit write and asserts nothing moved, so a
service that commits between the writes fails it.
"""

from __future__ import annotations

from sqlalchemy import text
from tests.test_api_flow import env  # noqa: F401  the API world this module drives
from tests.test_foundation_units import NOW

from tracex.infrastructure.jobs import leases
from tracex.security import audit


def test_a_delete_that_cannot_be_audited_changes_nothing(env) -> None:  # noqa: F811
    eng, _, login = env
    cl, h = login("a")
    pid = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    with eng.begin() as c:
        acc = c.execute(text("SELECT account_id FROM projects WHERE id=:p"), {"p": pid}).scalar_one()
        rid = c.execute(text("INSERT INTO reviews(project_id,request_digest,idempotency_key,requested_by) "
                             "VALUES (:p,'d','delete-order',:a) RETURNING id"), {"p": pid, "a": acc}).scalar_one()
        run = c.execute(text("INSERT INTO review_runs(project_id,review_id) VALUES (:p,:r) RETURNING id"),
                        {"p": pid, "r": rid}).scalar_one()
        c.execute(text("INSERT INTO jobs(project_id,run_id,idempotency_key) VALUES (:p,:r,:k)"),
                  {"p": pid, "r": run, "k": f"run:{run}"})

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("the audit store is unreachable")

    original = audit.record
    audit.record = refuse  # type: ignore[assignment]
    try:
        r = cl.delete(f"/v1/projects/{pid}", headers=h)
    finally:
        audit.record = original  # type: ignore[assignment]

    assert r.status_code == 500 and r.json()["code"] == "internal_error"
    # Nothing moved: the project is still readable and its work is still queued, so the rollback covered all three
    # writes. A service that opened its own transaction, or committed between them, would leave 'deleting' here.
    assert cl.get(f"/v1/projects/{pid}", headers=h).status_code == 200
    with eng.connect() as c:
        assert c.execute(text("SELECT state FROM projects WHERE id=:p"), {"p": pid}).scalar_one() == "active"
        assert c.execute(text("SELECT state FROM jobs WHERE project_id=:p"), {"p": pid}).scalar_one() == "queued"
        assert c.execute(text("SELECT state FROM review_runs WHERE project_id=:p"), {"p": pid}).scalar_one() == "queued"


def test_a_successful_delete_stops_the_work_it_was_hiding(env) -> None:  # noqa: F811
    """The same three writes, this time allowed: access goes, the queued work stops, and the project reads as gone."""
    eng, _, login = env
    cl, h = login("a")
    pid = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    with eng.begin() as c:
        acc = c.execute(text("SELECT account_id FROM projects WHERE id=:p"), {"p": pid}).scalar_one()
        rid = c.execute(text("INSERT INTO reviews(project_id,request_digest,idempotency_key,requested_by) "
                             "VALUES (:p,'d','delete-order-2',:a) RETURNING id"), {"p": pid, "a": acc}).scalar_one()
        run = c.execute(text("INSERT INTO review_runs(project_id,review_id) VALUES (:p,:r) RETURNING id"),
                        {"p": pid, "r": rid}).scalar_one()
        c.execute(text("INSERT INTO jobs(project_id,run_id,idempotency_key) VALUES (:p,:r,:k)"),
                  {"p": pid, "r": run, "k": f"run:{run}"})

    assert cl.delete(f"/v1/projects/{pid}", headers=h).status_code == 202
    assert cl.get(f"/v1/projects/{pid}", headers=h).status_code == 404
    with eng.connect() as c:
        assert c.execute(text("SELECT state FROM jobs WHERE project_id=:p"), {"p": pid}).scalar_one() == "cancelled"
        assert c.execute(text("SELECT state FROM review_runs WHERE project_id=:p"), {"p": pid}).scalar_one() == "cancelled"
        assert c.execute(text("SELECT count(*) FROM audit_events WHERE project_id=:p AND event_type='project.delete'"),
                         {"p": pid}).scalar_one() == 1


def _job(conn, project_id, key: str, state: str) -> str:
    """A run with one job in ``state``, for a project that already exists."""
    account = conn.execute(text("SELECT account_id FROM projects WHERE id=:p"), {"p": project_id}).scalar_one()
    review = conn.execute(text("INSERT INTO reviews(project_id,request_digest,idempotency_key,requested_by) "
                              "VALUES (:p,'d',:k,:a) RETURNING id"),
                          {"p": project_id, "k": f"delete-{key}", "a": account}).scalar_one()
    run = conn.execute(text("INSERT INTO review_runs(project_id,review_id) VALUES (:p,:r) RETURNING id"),
                       {"p": project_id, "r": review}).scalar_one()
    return str(conn.execute(text("INSERT INTO jobs(project_id,run_id,idempotency_key,state,lease_until) "
                                 "VALUES (:p,:r,:k,:s, CASE WHEN :s = 'leased' THEN now() + interval '1 hour' END) "
                                 "RETURNING id"),
                            {"p": project_id, "r": run, "k": f"run:{key}", "s": state}).scalar_one())


def test_the_delete_stops_every_job_of_that_project_and_no_other(env) -> None:  # noqa: F811
    """The statement moved into `leases.cancel_for_project`; the delete used to carry its own copy of it.

    A copy is how the `agent_runs` close drifted - a change reached one caller and not the other - so this pins the
    write where it lives now: a queued job and a leased one are both cancelled, `lease_until` is cleared and
    `updated_at` moved, and a job belonging to another project is left exactly as it was.
    """
    eng, _, login = env
    cl, h = login("a")
    pid = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    other = cl.post("/v1/projects", json={"name": "q"}, headers=h).json()["id"]
    with eng.begin() as c:
        queued = _job(c, pid, "queued", "queued")
        leased = _job(c, pid, "leased", "leased")
        untouched = _job(c, other, "other", "queued")

        leases.cancel_for_project(c, pid, NOW)

        rows = dict(c.execute(text("SELECT id::text, state FROM jobs WHERE id IN (:a,:b,:c)"),
                              {"a": queued, "b": leased, "c": untouched}).all())
        assert rows == {queued: "cancelled", leased: "cancelled", untouched: "queued"}
        assert c.execute(text("SELECT lease_until FROM jobs WHERE id=:i"), {"i": leased}).scalar_one() is None
        assert c.execute(text("SELECT updated_at FROM jobs WHERE id=:i"), {"i": queued}).scalar_one() == NOW
