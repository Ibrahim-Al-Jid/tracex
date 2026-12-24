"""A contract is accepted without rewriting and stored as the bytes it was accepted as (E1.2).

The two promises the tests hold: a document with awkward whitespace, unsorted keys and a trailing newline comes back
byte-for-byte (so nothing re-serialised it), and a document whose reference leaves it is refused before anything is
written. The size limit is passed in rather than read from config, because the config key lands with the code that
enforces it (H-3).
"""

from __future__ import annotations

import hashlib
import uuid

import pytest
from sqlalchemy import Engine, text
from tests.test_api_flow import env  # noqa: F401  the API world, for its object store

from tracex.core.errors import PayloadTooLarge, Unprocessable
from tracex.core.ids import parse_id
from tracex.modules.intake import contracts

#: Deliberately not canonical: unsorted keys, four-space indentation, a blank line, a trailing newline.
CONTRACT = (b'{\n    "openapi": "3.0.3",\n    "info": {"title": "acme", "version": "1.0"},\n'
            b'    "paths": {"/pets": {"get": {"responses": {"200": {"$ref": "#/components/schemas/Pet"}}}}},\n\n'
            b'    "components": {"schemas": {"Pet": {"type": "object"}}}\n}\n')
REMOTE = b'{"openapi": "3.0.3", "paths": {"/p": {"get": {"responses": {"200": {"$ref": "https://x.test/s.json"}}}}}}'


def _asset(engine: Engine, project_id, kind: str) -> str:
    with engine.begin() as c:
        return str(c.execute(text("INSERT INTO assets(project_id,kind,identifier) VALUES (:p,:k,:i) RETURNING id"),
                             {"p": project_id, "k": kind, "i": f"{kind}-1"}).scalar_one())


def test_an_accepted_contract_comes_back_byte_for_byte(env) -> None:  # noqa: F811
    eng, store, login = env
    cl, h = login("contract-roundtrip")
    project = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    accepted = contracts.accept(CONTRACT, max_bytes=5 * 1024 * 1024)
    with eng.begin() as c:
        asset = _asset(eng, project, "url")
        written = contracts.store(c, store=store, project_id=project, asset_id=asset, label="acme-api",
                                  accepted=accepted, actor_id=None)
    with eng.begin() as c:
        back = contracts.read(c, store=store, project_id=project, artifact_version_id=str(written.artifact_version_id))
        kind = c.execute(text("SELECT kind FROM artifacts WHERE id=:i"), {"i": written.artifact_id}).scalar_one()
    assert back == CONTRACT
    assert kind == "openapi"
    assert written.digest == hashlib.sha256(CONTRACT).hexdigest()
    assert written.size_bytes == len(CONTRACT)


def test_a_remote_reference_is_refused_before_anything_is_stored(env) -> None:  # noqa: F811
    eng, store, login = env
    cl, h = login("contract-remote-ref")
    project = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    with pytest.raises(Unprocessable) as refused:
        contracts.accept(REMOTE, max_bytes=5 * 1024 * 1024)
    assert "local to the document" in str(refused.value)
    with eng.begin() as c:
        assert c.execute(text("SELECT count(*) FROM artifacts WHERE project_id=:p"),
                         {"p": project}).scalar_one() == 0


def test_a_label_that_is_only_whitespace_is_refused_before_anything_is_written(env) -> None:  # noqa: F811
    """A name the owner cannot read back is not a name: the label is trimmed, and an empty result is refused."""
    eng, store, login = env
    cl, h = login("contract-blank-label")
    project = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    accepted = contracts.accept(CONTRACT, max_bytes=5 * 1024 * 1024)
    with eng.begin() as c:
        asset = _asset(eng, project, "url")
        with pytest.raises(Unprocessable) as refused:
            contracts.store(c, store=store, project_id=project, asset_id=asset, label="   ",
                            accepted=accepted, actor_id=None)
    assert "needs a label" in str(refused.value)
    with eng.begin() as c:
        assert c.execute(text("SELECT count(*) FROM artifacts WHERE project_id=:p"),
                         {"p": project}).scalar_one() == 0


def test_a_well_formed_asset_id_that_is_not_in_the_project_is_refused(env) -> None:  # noqa: F811
    """The id parses, so the refusal is the missing row rather than a malformed id."""
    eng, store, login = env
    cl, h = login("contract-missing-asset")
    project = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    accepted = contracts.accept(CONTRACT, max_bytes=5 * 1024 * 1024)
    absent = str(uuid.uuid4())
    assert parse_id(absent) is not None
    with eng.begin() as c, pytest.raises(Unprocessable) as refused:
        contracts.store(c, store=store, project_id=project, asset_id=absent, label="acme-api",
                        accepted=accepted, actor_id=None)
    assert "does not exist in this project" in str(refused.value)


def test_a_document_over_the_limit_is_refused_on_its_bytes(env) -> None:  # noqa: F811
    with pytest.raises(PayloadTooLarge):
        contracts.accept(CONTRACT, max_bytes=16)


def test_a_contract_does_not_attach_to_a_source_tree(env) -> None:  # noqa: F811
    eng, store, login = env
    cl, h = login("contract-wrong-asset")
    project = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    accepted = contracts.accept(CONTRACT, max_bytes=5 * 1024 * 1024)
    with eng.begin() as c:
        asset = _asset(eng, project, "source")
        with pytest.raises(Unprocessable) as refused:
            contracts.store(c, store=store, project_id=project, asset_id=asset, label="x", accepted=accepted,
                            actor_id=None)
        assert "url, openapi" in str(refused.value)


def test_a_contract_in_another_project_is_not_readable(env) -> None:  # noqa: F811
    eng, store, login = env
    cl, h = login("contract-cross-project")
    mine = cl.post("/v1/projects", json={"name": "mine"}, headers=h).json()["id"]
    other = cl.post("/v1/projects", json={"name": "other"}, headers=h).json()["id"]
    accepted = contracts.accept(CONTRACT, max_bytes=5 * 1024 * 1024)
    with eng.begin() as c:
        asset = _asset(eng, mine, "url")
        written = contracts.store(c, store=store, project_id=mine, asset_id=asset, label="acme-api",
                                  accepted=accepted, actor_id=None)
    with eng.begin() as c, pytest.raises(Unprocessable):
        contracts.read(c, store=store, project_id=other, artifact_version_id=str(written.artifact_version_id))


def test_the_storage_is_audited(env) -> None:  # noqa: F811
    eng, store, login = env
    cl, h = login("contract-audit")
    project = cl.post("/v1/projects", json={"name": "p"}, headers=h).json()["id"]
    accepted = contracts.accept(CONTRACT, max_bytes=5 * 1024 * 1024)
    with eng.begin() as c:
        asset = _asset(eng, project, "url")
        written = contracts.store(c, store=store, project_id=project, asset_id=asset, label="acme-api",
                                  accepted=accepted, actor_id=None)
        row = c.execute(text("SELECT event_type,outcome FROM audit_events WHERE target_id=:t"),
                        {"t": str(written.artifact_version_id)}).first()
    assert row is not None and (row.event_type, row.outcome) == ("artifact.contract", "allowed")
