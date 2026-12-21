"""UNC-13: a retried verify is meant to be a second attempt, and that is now the recorded contract.

The item asked whether an unkeyed mutation's retry is meant to produce a second effect, with the verification route as
the case: it inserts a history row on every call, so a retried verify leaves two rows. There is no author to ask, so the
answer is settled from the code and recorded here as the contract: verification history is the record of attempts, so a
second call is a second attempt. Two calls mean two history rows and still one connection row.

This is the same evidence IMP-27's per-route table carries, kept separate because UNC-13 is its own item with its own
answer rather than a footnote to the retry-semantics table.
"""

from __future__ import annotations

from sqlalchemy import text
from tests.test_api_flow import env  # noqa: F401  (shared PostgreSQL-backed API fixture)

KEY = "fixture-api-key-not-a-real-credential"


def test_a_retried_verify_is_a_second_attempt_not_a_second_connection(env):  # noqa: F811
    eng, _, login = env
    cl, h = login("unc13")
    created = cl.post("/v1/model-connections", json={"provider": "fake", "api_key": KEY}, headers=h)
    assert created.status_code == 201, created.text
    cid = created.json()["id"]

    first = cl.post(f"/v1/model-connections/{cid}/verify", headers=h)
    second = cl.post(f"/v1/model-connections/{cid}/verify", headers=h)
    assert first.status_code == 200 and second.status_code == 200, (first.text, second.text)
    assert first.json()["status"] == second.json()["status"] == "ready"

    with eng.connect() as c:
        history = c.execute(text("SELECT count(*) FROM model_connection_verification_history WHERE model_connection_id=:i"),
                            {"i": cid}).scalar_one()
        connections = c.execute(text("SELECT count(*) FROM model_connections WHERE id=:i"), {"i": cid}).scalar_one()
    assert (history, connections) == (2, 1), f"a retried verify made {history} history rows and {connections} connections"
