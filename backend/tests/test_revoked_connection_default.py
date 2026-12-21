"""ERR-27: revoking a connection stops naming it as the account's default.

A default that names a revoked connection made the review screen offer a model the scan could not resolve, and the
scan route answered a bare 404, which reads as "your project is gone" rather than "that connection was revoked". The
default is cleared in the same transaction as the revoke, and a default naming another connection is left alone.
"""

from __future__ import annotations

from tests.test_api_flow import env  # noqa: F401  (shared PostgreSQL-backed API fixture)

KEY = "fixture-api-key-not-a-real-credential"
IDEMPOTENCY_KEY = "fixture-idempotency-key-not-a-real-value"  # synthetic, never a live key


def _ready_connection(cl, h) -> str:  # noqa: ANN001
    created = cl.post("/v1/model-connections", json={"provider": "fake", "api_key": KEY}, headers=h)
    assert created.status_code == 201, created.text
    cid = created.json()["id"]
    assert cl.post(f"/v1/model-connections/{cid}/verify", headers=h).status_code == 200
    return cid


def test_revoking_the_default_connection_clears_the_default(env):  # noqa: F811
    _, _, login = env
    cl, h = login("revoke-default")
    first = _ready_connection(cl, h)
    second = _ready_connection(cl, h)
    chosen = cl.put("/v1/account/default-model",
                    json={"preference": {"connection_id": first, "model_id": "fake-small"}}, headers=h)
    assert chosen.status_code == 200 and chosen.json()["default_model"]["connection_id"] == first

    assert cl.delete(
        f"/v1/model-connections/{first}", headers={**h, "Idempotency-Key": IDEMPOTENCY_KEY}
    ).status_code in (200, 204)
    account = cl.get("/v1/account", headers=h)
    assert account.status_code == 200
    assert account.json()["default_model"] is None, "the default still names the revoked connection"

    # The other connection is untouched and can still be chosen, so the clear is about this connection, not a reset.
    again = cl.put("/v1/account/default-model",
                   json={"preference": {"connection_id": second, "model_id": "fake-small"}}, headers=h)
    assert again.status_code == 200 and again.json()["default_model"]["connection_id"] == second


def test_revoking_another_connection_leaves_the_default_alone(env):  # noqa: F811
    _, _, login = env
    cl, h = login("revoke-other")
    chosen = _ready_connection(cl, h)
    spare = _ready_connection(cl, h)
    assert cl.put("/v1/account/default-model",
                  json={"preference": {"connection_id": chosen, "model_id": "fake-small"}}, headers=h).status_code == 200

    assert cl.delete(f"/v1/model-connections/{spare}", headers={**h, "Idempotency-Key": "revoke-other-1"}).status_code in (200, 204)
    account = cl.get("/v1/account", headers=h)
    assert account.json()["default_model"]["connection_id"] == chosen, "an unrelated revoke cleared the default"
