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


def _listed(cl, h, pid: str, **params):  # noqa: ANN001, ANN202
    return cl.get(f"/v1/projects/{pid}/artifact-links", params=params, headers=h)


def test_the_list_answers_an_empty_page_for_a_project_with_no_links(env) -> None:  # noqa: F811
    """A project that has recorded nothing answers an empty page, not a 404: the list exists and is empty."""
    _eng, _store, login = env
    cl, h = login("link-list-empty")
    pid = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]

    answer = _listed(cl, h, pid)

    assert answer.status_code == 200, answer.text
    assert answer.json() == {"items": [], "next_cursor": None}


def test_a_recorded_link_is_listed_with_the_verdict_the_row_holds(env) -> None:  # noqa: F811
    """What the list answers is the stored row, so the verdict and the reason are the ones the create route wrote."""
    _eng, _store, login = env
    cl, h = login("link-list-one")
    pid = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    left, left_digest = _version(cl, h, pid, identifier="https://a.example/openapi.json")
    right, right_digest = _version(cl, h, pid, identifier="https://b.example/openapi.json")
    created = _link(cl, h, pid, left, left_digest, right, right_digest)
    assert created.status_code == 201, created.text

    answer = _listed(cl, h, pid)

    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["next_cursor"] is None
    assert len(body["items"]) == 1
    listed = body["items"][0]
    assert listed["id"] == created.json()["id"]
    assert listed["left_artifact_version_id"] == left and listed["right_artifact_version_id"] == right
    assert listed["state"] == "verified" and listed["reason"] is None
    assert listed["relation"] == "references"


def test_a_page_carries_its_own_cursor_and_the_next_page_continues_from_it(env) -> None:  # noqa: F811
    """Two links, a page size of one: the first page hands back a cursor, the second page is the other link.

    The cursor is the keyset of the last row the caller saw, so a row added between the two requests does not appear on
    the second page: the page continues forward from that row rather than from the start of the list.
    """
    _eng, _store, login = env
    cl, h = login("link-list-paged")
    pid = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    a, a_digest = _version(cl, h, pid, identifier="https://a.example/openapi.json")
    b, b_digest = _version(cl, h, pid, identifier="https://b.example/openapi.json")
    first = _link(cl, h, pid, a, a_digest, b, b_digest)
    second = _link(cl, h, pid, b, b_digest, a, a_digest)
    assert (first.status_code, second.status_code) == (201, 201)

    page_one = _listed(cl, h, pid, limit=1)
    assert page_one.status_code == 200, page_one.text
    assert [item["id"] for item in page_one.json()["items"]] == [first.json()["id"]]
    cursor = page_one.json()["next_cursor"]
    assert cursor

    page_two = _listed(cl, h, pid, limit=1, cursor=cursor)
    assert page_two.status_code == 200, page_two.text
    assert [item["id"] for item in page_two.json()["items"]] == [second.json()["id"]]
    assert page_two.json()["next_cursor"] is None


def test_another_account_gets_the_same_answer_a_missing_project_gets(env) -> None:  # noqa: F811
    """Account isolation: the list is not a way to learn that a project id exists."""
    _eng, _store, login = env
    owner, owner_headers = login("link-list-owner")
    pid = owner.post("/v1/projects", json={"name": "p"}, headers=owner_headers).json()["id"]
    a, a_digest = _version(owner, owner_headers, pid, identifier="https://a.example/openapi.json")
    b, b_digest = _version(owner, owner_headers, pid, identifier="https://b.example/openapi.json")
    assert _link(owner, owner_headers, pid, a, a_digest, b, b_digest).status_code == 201

    other, other_headers = login("link-list-other")
    theirs = _listed(other, other_headers, pid)
    missing = _listed(other, other_headers, str(uuid.uuid4()))

    assert theirs.status_code == 404, theirs.text
    assert missing.status_code == 404, missing.text
    assert theirs.json()["code"] == missing.json()["code"]
    assert theirs.json()["message"] == missing.json()["message"]


def test_a_cursor_from_another_list_is_refused_as_malformed(env) -> None:  # noqa: F811
    """The cursor is bound to this list: the assets list's cursor is not a link cursor, and is refused rather than read."""
    _eng, _store, login = env
    cl, h = login("link-list-cursor")
    pid = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    for name in ("https://a.example/openapi.json", "https://b.example/openapi.json"):
        assert cl.post(f"/v1/projects/{pid}/assets", json={"identifier": name, "kind": "url"},
                       headers=h).status_code == 201
    assets = cl.get(f"/v1/projects/{pid}/assets", params={"limit": 1}, headers=h)
    assert assets.status_code == 200, assets.text
    foreign = assets.json()["next_cursor"]
    assert foreign

    answer = _listed(cl, h, pid, cursor=foreign)

    assert answer.status_code == 400, answer.text
    assert answer.json()["code"] == "invalid_cursor"


def test_the_list_rows_carry_no_digest_at_all(env) -> None:  # noqa: F811
    """The list is an index: the digests are the create answer's, and a row here does not repeat them.

    Asserted on the API's own output rather than on what a screen chooses to render, because the decision is about the
    response shape: a client cannot show a field the server does not send, and the absence is what has to hold.
    """
    _eng, _store, login = env
    cl, h = login("link-list-narrow")
    pid = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    left, left_digest = _version(cl, h, pid, identifier="https://a.example/openapi.json")
    right, right_digest = _version(cl, h, pid, identifier="https://b.example/openapi.json")
    assert _link(cl, h, pid, left, left_digest, right, right_digest).status_code == 201

    rows = _listed(cl, h, pid).json()["items"]

    assert len(rows) == 1
    assert set(rows[0]) == {"id", "left_artifact_version_id", "right_artifact_version_id", "relation", "state",
                            "reason", "created_at"}
