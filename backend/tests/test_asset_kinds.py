"""An asset's kind is chosen from a vocabulary, and the database and the contract hold the same one (TX-077).

`assets.kind` was written as the literal `'source'` in the insert and the CHECK allowed nothing else, so an asset could
only ever be one thing and a request could not say otherwise. These tests pin the three places that have to agree: the
request, the service, and the check constraint a row has to pass.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from tests.test_api_flow import env, setup_project, zip_bytes  # noqa: F401  the API world
from tests.test_foundation_units import NOW  # noqa: F401

from tracex.core.errors import Unprocessable
from tracex.infrastructure.database.schema import ASSET_KINDS
from tracex.modules.assets import service as assets


def test_the_vocabulary_is_the_four_kinds_the_plan_names() -> None:
    """`policy` joins the three phase 3 intake names (P6.1). The route that creates an asset still lists three, so the
    fourth is reachable from the service and the database first; the vocabulary is the one that has to hold it."""
    assert ASSET_KINDS == ("source", "url", "openapi", "policy")


def test_an_asset_is_created_with_the_kind_the_caller_asked_for(env) -> None:  # noqa: F811
    """The round trip: the kind goes in the request, is stored, and comes back on the list."""
    _eng, _store, login = env
    cl, h = login("kinds")
    pid, _aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    address = "https://api.example.com/openapi.json"
    created = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": address, "kind": "url"}, headers=h)
    assert created.status_code == 201, created.text
    assert created.json()["kind"] == "url"
    listed = cl.get(f"/v1/projects/{pid}/assets", headers=h).json()["items"]
    assert (address, "url") in [(a["identifier"], a["kind"]) for a in listed]


def test_an_asset_with_no_kind_is_a_source(env) -> None:  # noqa: F811
    """Every asset that existed before this change was a source, so the default has to keep saying so."""
    _eng, _store, login = env
    cl, h = login("kinds-default")
    pid, _aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    created = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": "repo-two"}, headers=h)
    assert created.status_code == 201, created.text
    assert created.json()["kind"] == "source"


def test_the_service_refuses_a_kind_outside_the_vocabulary_on_its_own(engine) -> None:  # type: ignore[no-untyped-def]
    """The two layers are proved separately, and this is the one the request model cannot stand in for.

    ``AssetIn.kind`` is a ``Literal``, so pydantic refuses ``database`` before the service is reached. Relax that to
    ``str`` and every other test still passes while the service writes a kind the check forbids. This calls the service
    directly, so the guard is executed by something that would fail if it were removed.
    """
    from helpers import make_world  # noqa: PLC0415 - only this test needs a bare project row

    world = make_world(engine)
    with engine.begin() as c:
        with pytest.raises(Unprocessable):
            assets.create(c, project_id=world["project_id"], identifier="service-check", kind="database")
        made = assets.create(c, project_id=world["project_id"], identifier="service-check", kind="url")
        assert made.kind == "url"


def test_uniqueness_is_per_identifier_and_kind(env) -> None:  # noqa: F811
    """BE-15/API-12's third proof: the same identifier may exist once per kind, and only once.

    The unique constraint is ``(project_id, kind, identifier)``, so a source and an openapi document may share a name -
    they are different assets - while a second source under the same name is a conflict. A ``url`` cannot be part of this
    comparison any more: its identifier is an address, so it shares no name space with the kinds that are names.
    """
    _eng, _store, login = env
    cl, h = login("kinds-unique")
    pid, _aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    source = {"identifier": "shared-name", "kind": "source"}
    assert cl.post(f"/v1/projects/{pid}/assets", json=source, headers=h).status_code == 201
    assert cl.post(f"/v1/projects/{pid}/assets", json=source, headers=h).status_code == 409
    openapi = {"identifier": "shared-name", "kind": "openapi"}
    assert cl.post(f"/v1/projects/{pid}/assets", json=openapi, headers=h).status_code == 201
    kinds = sorted(a["kind"] for a in cl.get(f"/v1/projects/{pid}/assets", headers=h).json()["items"]
                   if a["identifier"] == "shared-name")
    assert kinds == ["openapi", "source"]


def test_a_kind_outside_the_vocabulary_is_refused_before_anything_is_written(env) -> None:  # noqa: F811
    _eng, _store, login = env
    cl, h = login("kinds-refused")
    pid, _aid, _, _ = setup_project(cl, h, zip_bytes({"a.js": b"1"}))
    refused = cl.post(f"/v1/projects/{pid}/assets", json={"identifier": "repo-three", "kind": "database"}, headers=h)
    assert refused.status_code == 422, refused.text


def test_the_database_refuses_a_kind_the_vocabulary_does_not_hold(engine) -> None:  # type: ignore[no-untyped-def]
    """The check constraint is the third place the vocabulary lives, and the one a direct insert meets."""
    from helpers import make_world  # noqa: PLC0415 - only this test needs a bare project row

    world = make_world(engine)
    with engine.begin() as c, pytest.raises(IntegrityError):
        c.execute(text("INSERT INTO assets(project_id,kind,identifier) VALUES (:p,'database','x')"),
                  {"p": world["project_id"]})
