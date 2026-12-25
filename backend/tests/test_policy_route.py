"""The policy route: a document arrives as a stream and leaves as an artifact version of kind policy (P6.1, storage).

What this file proves is storage and the digest relationship, and nothing about meaning. The document is stored as the
bytes that arrived, the version's digest is the SHA-256 of exactly those bytes, and reading the stored object back
through the store returns bytes that hash to the same value - the one thing a reader that compares a digest depends on.
Nothing here asserts that a policy was read, understood or enforced, because nothing in this batch does that.

The asset half is proved too: `kind: policy` is accepted by the asset route, which is the API catching up with a schema
that already carried the kind.
"""

from __future__ import annotations

import hashlib
import uuid

import pytest
from sqlalchemy import text
from tests.test_api_flow import env, setup_project, zip_bytes  # noqa: F401  the API world

from tracex.api.idempotency import REPLAYED_HEADER
from tracex.core.errors import Unprocessable
from tracex.core.limits import load_limits
from tracex.modules.intake import policies as policy_service

POLICY = b'{"version": 1, "statements": [{"effect": "deny", "action": "delete", "resource": "billing/*"}]}'
OTHER = b'{"version": 1, "statements": []}'


def _asset(cl, h, pid: str, kind: str = "policy") -> str:  # noqa: ANN001
    made = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": "acme-internal-policy", "kind": kind}, headers=h)
    assert made.status_code == 201, made.text
    return made.json()["id"]


def _post(cl, h, pid: str, asset: str, body: bytes, key: str, label: str = "acme-policy"):  # noqa: ANN001, ANN202
    return cl.post(f"/v1/projects/{pid}/assets/{asset}/policies", params={"label": label},
                   content=body, headers={**h, "Idempotency-Key": key, "Content-Type": "application/octet-stream"})


def _policy_versions(eng, pid: str) -> int:  # noqa: ANN001
    """How many policy versions this project holds: the zip `setup_project` stores is not one of them."""
    with eng.connect() as c:
        return c.execute(text("SELECT count(*) FROM artifact_versions v JOIN artifacts a ON a.id=v.artifact_id "
                              "WHERE v.project_id=:p AND a.kind='policy'"), {"p": pid}).scalar_one()


def test_a_policy_asset_is_accepted_by_the_asset_route(env) -> None:  # noqa: F811
    _eng, _store, login = env
    cl, h = login("policy-asset")
    pid = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]

    made = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": "acme-internal-policy", "kind": "policy"},
                   headers=h)

    assert made.status_code == 201, made.text
    assert made.json()["kind"] == "policy"


def test_a_policy_is_stored_as_the_bytes_it_arrived_as(env) -> None:  # noqa: F811
    eng, store, login = env
    cl, h = login("policy-store")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)

    made = _post(cl, h, pid, asset, POLICY, "policy-key-0001")

    assert made.status_code == 201, made.text
    body = made.json()
    assert body["digest"] == hashlib.sha256(POLICY).hexdigest()
    assert body["size_bytes"] == len(POLICY)
    assert body["label"] == "acme-policy"
    with eng.connect() as c:
        kind = c.execute(text("SELECT a.kind FROM artifacts a JOIN artifact_versions v ON v.artifact_id=a.id "
                              "WHERE v.id=:v"), {"v": body["id"]}).scalar_one()
    assert kind == "policy"
    # The interface a reader depends on: what was stored reads back and hashes to the recorded digest.
    with eng.begin() as c:
        assert policy_service.read_back(c, store=store, project_id=pid,
                                        artifact_version_id=body["id"]) == POLICY


def test_the_same_key_with_the_same_body_replays_and_a_different_body_conflicts(env) -> None:  # noqa: F811
    eng, _store, login = env
    cl, h = login("policy-idempotent")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)

    first = _post(cl, h, pid, asset, POLICY, "policy-key-0002")
    again = _post(cl, h, pid, asset, POLICY, "policy-key-0002")
    different = _post(cl, h, pid, asset, OTHER, "policy-key-0002")

    assert first.status_code == again.status_code == 201
    assert again.json()["id"] == first.json()["id"]
    assert again.headers.get(REPLAYED_HEADER) == "true"
    assert different.status_code == 409, different.text
    assert _policy_versions(eng, pid) == 1


def test_an_empty_document_and_a_foreign_asset_are_refused(env) -> None:  # noqa: F811
    eng, _store, login = env
    cl, h = login("policy-refused")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)
    source = _asset(cl, h, pid, kind="source")

    empty = _post(cl, h, pid, asset, b"", "policy-key-0003")
    wrong_kind = _post(cl, h, pid, source, POLICY, "policy-key-0004")
    stranger, stranger_h = login("policy-stranger")
    foreign = _post(stranger, stranger_h, pid, asset, POLICY, "policy-key-0005")

    assert empty.status_code == 422, empty.text
    assert wrong_kind.status_code == 422, wrong_kind.text
    assert foreign.status_code == 404, foreign.text
    assert _policy_versions(eng, pid) == 0


def test_a_document_over_the_configured_ceiling_is_refused_with_413(env) -> None:  # noqa: F811
    eng, _store, login = env
    cl, h = login("policy-too-big")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)
    cap = load_limits().openapi_or_policy_bytes

    answer = _post(cl, h, pid, asset, b"{" + b" " * cap, "policy-key-0006")

    assert answer.status_code == 413, answer.text
    assert str(cap) in answer.text
    assert _policy_versions(eng, pid) == 0


def _accepted():
    return policy_service.accept(POLICY, max_bytes=load_limits().openapi_or_policy_bytes)


def test_a_label_that_is_only_whitespace_is_refused_before_anything_is_written(env) -> None:  # noqa: F811
    """A name nobody can read back is not a name, and the refusal lands before a byte or a row exists."""
    eng, store, login = env
    cl, h = login("policy-blank-label")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    asset = _asset(cl, h, pid)

    with eng.begin() as c, pytest.raises(Unprocessable) as refused:
        policy_service.store(c, store=store, project_id=pid, asset_id=asset, label="   ",
                             accepted=_accepted(), actor_id=None)

    assert "needs a label" in str(refused.value)
    assert _policy_versions(eng, pid) == 0


def test_an_asset_that_is_missing_or_belongs_to_another_project_is_refused(env) -> None:  # noqa: F811
    """The asset has to be this project's: an id that never existed and an id from elsewhere answer the same way."""
    eng, store, login = env
    cl, h = login("policy-missing-asset")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    elsewhere = cl.post("/v1/projects", json={"name": "other"}, headers=h).json()["id"]
    foreign_asset = _asset(cl, h, elsewhere)

    for asset_id in (str(uuid.uuid4()), foreign_asset):
        with eng.begin() as c, pytest.raises(Unprocessable) as refused:
            policy_service.store(c, store=store, project_id=pid, asset_id=asset_id, label="acme-policy",
                                 accepted=_accepted(), actor_id=None)
        assert "does not exist in this project" in str(refused.value), asset_id

    assert _policy_versions(eng, pid) == 0


def test_reading_back_a_version_the_project_does_not_hold_is_refused(env) -> None:  # noqa: F811
    """A reader asking for a version outside its project gets a refusal, never bytes it might then trust."""
    eng, store, login = env
    cl, h = login("policy-readback-missing")
    pid, _a, _c, _d = setup_project(cl, h, zip_bytes({"a.js": b"1"}))

    with eng.begin() as c, pytest.raises(Unprocessable) as refused:
        policy_service.read_back(c, store=store, project_id=pid, artifact_version_id=str(uuid.uuid4()))

    assert "does not exist in this project" in str(refused.value)
