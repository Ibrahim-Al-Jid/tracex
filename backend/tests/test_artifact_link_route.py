"""The artifact-link route: one version refers to another, and the verdict is the digests' (P6.2).

Every test enters through the HTTP route. What is asserted is what a caller can see: 201 for a new pair, 200 for the same
pair re-verified, the reason on a mismatch and its absence on a verified link, and a refusal that writes nothing. The
ordered pair is the identity, so A to B and B to A are two statements.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from tests.test_api_flow import env  # noqa: F401  the API world

CONTRACT = b'{"openapi": "3.1.0", "info": {"title": "acme", "version": "1"}, "paths": {}}'


def _version(cl, h, pid: str, *, identifier: str) -> tuple[str, str]:
    """An asset of kind url, a contract stored against it, and the digest the route computed."""
    made = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": identifier, "kind": "url"}, headers=h)
    assert made.status_code == 201, made.text
    asset = made.json()["id"]
    stored = cl.post(f"/v1/projects/{pid}/assets/{asset}/contracts", params={"label": "acme-api"},
                     content=CONTRACT, headers={**h, "Idempotency-Key": f"contract-{uuid.uuid4().hex[:8]}-key",
                                                "Content-Type": "application/json"})
    assert stored.status_code == 201, stored.text
    return stored.json()["id"], stored.json()["digest"]


def _link(cl, h, pid: str, left: str, left_digest: str, right: str, right_digest: str):  # noqa: ANN001, ANN202
    return cl.post(f"/v1/projects/{pid}/artifact-links",
                   json={"left_artifact_version_id": left, "right_artifact_version_id": right,
                         "left_digest": left_digest, "right_digest": right_digest}, headers=h)


def _count(eng, pid: str) -> int:  # noqa: ANN001
    with eng.connect() as c:
        return c.execute(text("SELECT count(*) FROM artifact_links WHERE project_id=:p"), {"p": pid}).scalar_one()


def test_a_pair_whose_digests_match_is_verified_and_carries_no_reason(env) -> None:  # noqa: F811
    eng, _store, login = env
    cl, h = login("link-verified")
    pid = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    left, left_digest = _version(cl, h, pid, identifier="https://a.example/openapi.json")
    right, right_digest = _version(cl, h, pid, identifier="https://b.example/openapi.json")

    answer = _link(cl, h, pid, left, left_digest, right, right_digest)

    assert answer.status_code == 201, answer.text
    body = answer.json()
    assert body["state"] == "verified"
    assert body["reason"] is None
    assert body["left_artifact_version_id"] == left and body["right_artifact_version_id"] == right


def test_the_same_pair_again_is_the_same_row_with_the_latest_verdict(env) -> None:  # noqa: F811
    eng, _store, login = env
    cl, h = login("link-reverify")
    pid = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    left, left_digest = _version(cl, h, pid, identifier="https://a.example/openapi.json")
    right, right_digest = _version(cl, h, pid, identifier="https://b.example/openapi.json")

    first = _link(cl, h, pid, left, left_digest, right, right_digest)
    again = _link(cl, h, pid, left, left_digest, right, right_digest)

    assert (first.status_code, again.status_code) == (201, 200), (first.text, again.text)
    assert again.json()["id"] == first.json()["id"]
    assert _count(eng, pid) == 1


def test_a_disagreeing_digest_is_a_mismatch_naming_the_side_and_clears_when_it_agrees(env) -> None:  # noqa: F811
    eng, _store, login = env
    cl, h = login("link-mismatch")
    pid = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    left, left_digest = _version(cl, h, pid, identifier="https://a.example/openapi.json")
    right, right_digest = _version(cl, h, pid, identifier="https://b.example/openapi.json")

    wrong = _link(cl, h, pid, left, "0" * 64, right, right_digest)
    assert wrong.status_code == 201, wrong.text
    assert wrong.json()["state"] == "mismatch"
    assert "left" in wrong.json()["reason"]

    fixed = _link(cl, h, pid, left, left_digest, right, right_digest)
    assert fixed.status_code == 200, fixed.text
    assert fixed.json()["state"] == "verified"
    assert fixed.json()["reason"] is None
    assert fixed.json()["id"] == wrong.json()["id"]


def test_the_pair_is_ordered_so_the_reverse_is_its_own_row(env) -> None:  # noqa: F811
    eng, _store, login = env
    cl, h = login("link-ordered")
    pid = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    left, left_digest = _version(cl, h, pid, identifier="https://a.example/openapi.json")
    right, right_digest = _version(cl, h, pid, identifier="https://b.example/openapi.json")

    assert _link(cl, h, pid, left, left_digest, right, right_digest).status_code == 201
    reverse = _link(cl, h, pid, right, right_digest, left, left_digest)

    assert reverse.status_code == 201, reverse.text
    assert reverse.json()["id"] != _link(cl, h, pid, left, left_digest, right, right_digest).json()["id"]
    assert _count(eng, pid) == 2


@pytest.mark.parametrize("case", ["same_twice", "absent", "malformed", "bad_digest", "bad_relation"])
def test_a_refused_link_writes_no_row(env, case: str) -> None:  # noqa: F811
    eng, _store, login = env
    cl, h = login(f"link-refused-{case}")
    pid = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    left, left_digest = _version(cl, h, pid, identifier="https://a.example/openapi.json")
    right, right_digest = _version(cl, h, pid, identifier="https://b.example/openapi.json")

    if case == "same_twice":
        answer = _link(cl, h, pid, left, left_digest, left, left_digest)
    elif case == "absent":
        answer = _link(cl, h, pid, left, left_digest, "00000000-0000-0000-0000-000000000000", right_digest)
    elif case == "malformed":
        answer = _link(cl, h, pid, "not-a-uuid", left_digest, right, right_digest)
    elif case == "bad_digest":
        answer = _link(cl, h, pid, left, "not-a-digest", right, right_digest)
    else:
        answer = cl.post(f"/v1/projects/{pid}/artifact-links",
                         json={"left_artifact_version_id": left, "right_artifact_version_id": right,
                               "left_digest": left_digest, "right_digest": right_digest, "relation": "covers"},
                         headers=h)

    assert answer.status_code == 422, answer.text
    assert _count(eng, pid) == 0


def test_another_projects_link_request_answers_404(env) -> None:  # noqa: F811
    eng, _store, login = env
    cl, h = login("link-foreign")
    pid = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    left, left_digest = _version(cl, h, pid, identifier="https://a.example/openapi.json")
    right, right_digest = _version(cl, h, pid, identifier="https://b.example/openapi.json")
    stranger, stranger_h = login("link-stranger")

    answer = _link(stranger, stranger_h, pid, left, left_digest, right, right_digest)

    assert answer.status_code == 404

def test_a_link_to_a_superseded_version_is_refused_and_writes_nothing(env) -> None:  # noqa: F811
    """The guard, proven where the condition can be built.

    No route in this tree stores two versions of one artifact - a contract upload makes a new artifact - so the
    superseded row is written here, the way the schema allows it, and the route is then asked to link the older one.
    """
    eng, _store, login = env
    cl, h = login("link-superseded")
    pid = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    left, left_digest = _version(cl, h, pid, identifier="https://a.example/openapi.json")
    right, right_digest = _version(cl, h, pid, identifier="https://b.example/openapi.json")
    with eng.begin() as c:
        artifact = c.execute(text("SELECT artifact_id FROM artifact_versions WHERE id=:v"), {"v": left}).scalar_one()
        c.execute(text("INSERT INTO artifact_versions(project_id, artifact_id, object_key, object_version, digest, "
                       "size_bytes, provenance) VALUES (:p, :a, 'later', 'later', :d, 1, '{}'::jsonb)"),
                  {"p": pid, "a": artifact, "d": "b" * 64})

    answer = _link(cl, h, pid, left, left_digest, right, right_digest)

    assert answer.status_code == 422, answer.text
    assert "superseded" in answer.text
    assert _count(eng, pid) == 0
