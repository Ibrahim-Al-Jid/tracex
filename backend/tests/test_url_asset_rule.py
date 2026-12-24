"""A url asset's identifier is an http or https address, and every other kind's is still a name (E1.1).

The rule is kind-specific on purpose: the same field carries a repository name for a `source`, a document name for an
`openapi` asset, and an address for a `url`. A single pattern for all of them was either too wide (a URL accepted as a
repository name) or too narrow (a URL refused at all, which is where this item started).

The address is data. Nothing here normalises it - not the scheme's case, not a trailing slash, not percent-encoding - so
two strings that differ are two assets and the same string twice is a conflict. If a normalisation is ever wanted, it is
a decision to be argued for, not something this code does quietly.
"""

from __future__ import annotations

import pytest
from tests.test_api_flow import env, setup_project, zip_bytes  # noqa: F401  the API world

URL = "https://api.example.com/openapi.json"


def _project(cl, h) -> str:  # noqa: ANN001 - the client and headers the fixture hands back
    pid, _aid, _cid, _did = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    return pid


def test_a_https_url_is_created_and_stored_exactly_as_given(env) -> None:  # noqa: F811
    _eng, _store, login = env
    cl, h = login("url-rule-https")
    pid = _project(cl, h)

    made = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": URL, "kind": "url"}, headers=h)

    assert made.status_code == 201, made.text
    assert made.json()["identifier"] == URL
    assert made.json()["kind"] == "url"
    listed = cl.get(f"/v1/projects/{pid}/assets", headers=h).json()["items"]
    assert [a["identifier"] for a in listed if a["kind"] == "url"] == [URL]


def test_http_is_accepted_as_well_as_https(env) -> None:  # noqa: F811
    _eng, _store, login = env
    cl, h = login("url-rule-http")
    pid = _project(cl, h)

    made = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": "http://api.example.com/v1", "kind": "url"},
                   headers=h)

    assert made.status_code == 201, made.text


def test_the_same_url_twice_is_a_conflict(env) -> None:  # noqa: F811
    _eng, _store, login = env
    cl, h = login("url-rule-replay")
    pid = _project(cl, h)
    body = {"identifier": URL, "kind": "url"}

    assert cl.post(f"/v1/projects/{pid}/assets", json=body, headers=h).status_code == 201
    replay = cl.post(f"/v1/projects/{pid}/assets", json=body, headers=h)

    assert replay.status_code == 409, replay.text
    assert replay.json()["code"] == "conflict"


def test_two_urls_that_differ_only_by_a_trailing_slash_are_two_assets(env) -> None:  # noqa: F811
    """No normalisation: if a slash were stripped, the second call would be a 409 and the first asset would be lost."""
    _eng, _store, login = env
    cl, h = login("url-rule-normalisation")
    pid = _project(cl, h)

    first = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": URL, "kind": "url"}, headers=h)
    second = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": URL + "/", "kind": "url"}, headers=h)

    assert (first.status_code, second.status_code) == (201, 201), (first.text, second.text)
    listed = {a["identifier"] for a in cl.get(f"/v1/projects/{pid}/assets", headers=h).json()["items"]}
    assert {URL, URL + "/"} <= listed


@pytest.mark.parametrize("kind", ["source", "openapi"])
def test_every_other_kind_still_refuses_the_colon(env, kind: str) -> None:  # noqa: F811
    """The rule did not widen the other kinds: an address is not a repository name or a document name."""
    _eng, _store, login = env
    cl, h = login(f"url-rule-{kind}")
    pid = _project(cl, h)

    refused = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": URL, "kind": kind}, headers=h)

    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == "unprocessable"
    assert "identifier" in refused.json()["message"]


def test_a_url_asset_refuses_a_bare_name(env) -> None:  # noqa: F811
    """The rule is kind-specific in both directions: `url` is an address, not a name."""
    _eng, _store, login = env
    cl, h = login("url-rule-name-for-url")
    pid = _project(cl, h)

    refused = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": "api-example-com", "kind": "url"}, headers=h)

    assert refused.status_code == 422, refused.text
    assert "identifier" in refused.json()["message"]


@pytest.mark.parametrize("identifier", ["javascript:alert(1)", "file:///etc/passwd", "data:text/plain,hello",
                                        "ftp://api.example.com/spec"])
def test_a_scheme_other_than_http_or_https_is_refused(env, identifier: str) -> None:  # noqa: F811
    _eng, _store, login = env
    cl, h = login("url-rule-scheme")
    pid = _project(cl, h)

    refused = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": identifier, "kind": "url"}, headers=h)

    assert refused.status_code == 422, refused.text


def test_a_url_over_the_length_bound_is_refused(env) -> None:  # noqa: F811
    _eng, _store, login = env
    cl, h = login("url-rule-length")
    pid = _project(cl, h)
    long_url = "https://api.example.com/" + "a" * 200

    refused = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": long_url, "kind": "url"}, headers=h)

    assert refused.status_code == 422, refused.text
