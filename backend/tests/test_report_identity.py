"""The report body carries the stored project and asset ids, not ids of its own.

Two consecutive runs of one snapshot are two databases, each with a fresh project row and a fresh asset row, so their
ids differ by construction. What has to hold is that each body carries the id of the row its own run read: the first
test asserts the body against the stored rows, not against the other body, so a body that minted an id fails there
whatever the other run did. The other two keep `parity_projection` honest: it replaces the two ids with a placeholder
instead of dropping the blocks, so a body that is missing either block still fails parity.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text
from tests.test_fixture_suite import _database, parity_projection, run_fixture

FIXTURE = "catalog/checks/CAP-WK-016-koa-cors/fixtures/clean"


def _body(**overrides):  # type: ignore[no-untyped-def]
    body = {
        "project": {"id": "p-1", "name": "p"},
        "asset": {"id": "a-1", "identifier": "repo"},
        "status": "completed",
        "findings": [],
    }
    body.update(overrides)
    return body


@pytest.mark.parametrize("n", [0, 1])
def test_the_body_carries_the_stored_project_and_asset_ids(pg_admin_url, tmp_path, n):  # type: ignore[no-untyped-def]
    (tmp_path / str(n)).mkdir()
    with _database(pg_admin_url) as url:
        _state, payload = run_fixture(url, tmp_path / str(n), FIXTURE)
        engine = create_engine(url)
        with engine.connect() as c:
            project_id = c.execute(text("SELECT project_id FROM reports")).scalar_one()
            asset_id = c.execute(text("SELECT asset_id FROM run_scopes")).scalar_one()
        engine.dispose()
    assert payload["project"]["id"] == str(project_id), "project.id is not the stored project id"
    assert payload["asset"]["id"] == str(asset_id), "asset.id is not the stored asset id"


def test_two_runs_whose_ids_differ_still_project_the_same() -> None:
    """The normalisation is what makes the parity test possible; it must not be the thing that hides a missing block."""
    left = _body()
    right = _body(project={"id": "p-2", "name": "p"}, asset={"id": "a-2", "identifier": "repo"})
    assert left != right
    assert parity_projection(left) == parity_projection(right)


def test_a_body_without_the_project_block_fails_parity() -> None:
    left = _body()
    right = _body()
    del right["project"]
    assert parity_projection(left) != parity_projection(right)


def test_a_body_without_the_asset_block_fails_parity() -> None:
    left = _body()
    right = _body()
    del right["asset"]
    assert parity_projection(left) != parity_projection(right)
