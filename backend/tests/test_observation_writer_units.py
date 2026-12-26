"""The observation writer's own refusals, without a database (E1.3).

Three of the writer's refusals are hard to reach through the route: the route validates the record shape with pydantic
before the writer sees it, resolves the asset itself before calling ``write``, and cannot produce a constraint failure
that is not the duplicate key. Each one is still a refusal a caller can meet if a caller is not the route, so each is
asserted here on the writer alone, against a connection that answers the asset read and does what the test tells it to.

What is held: the refusal names the record's position and the missing part and echoes nothing the record held, an asset
outside the project is refused before a row is attempted, and a constraint that is not the duplicate key is re-raised
rather than dressed as a conflict.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy.exc import IntegrityError

from tracex.core.errors import Conflict, Unprocessable
from tracex.modules.intake import observations

MARKER = "customer-secret-marker"


def _record(*, source: str = "acme", environment: str = "production", content: Any | None = None) -> Any:
    return observations.Record(source=source, captured_at=datetime(2026, 12, 20, tzinfo=UTC), environment=environment,
                               content={"blob": MARKER} if content is None else content)


class _Result:
    def __init__(self, row: Any) -> None:
        self._row = row

    def first(self) -> Any:
        return self._row


class _Row:
    id = "row-1"
    created_at = None


class _Conn:
    """Answers the asset read with ``asset_row``, then raises ``insert_error`` instead of inserting when given one."""

    def __init__(self, asset_row: Any, insert_error: Exception | None = None) -> None:
        self.asset_row = asset_row
        self.insert_error = insert_error
        self.statements: list[str] = []

    def execute(self, statement: Any, params: dict[str, Any] | None = None) -> _Result:
        text = str(statement)
        self.statements.append(text)
        if "FROM assets" in text:
            return _Result(self.asset_row)
        if self.insert_error is not None:
            raise self.insert_error
        return _Result(_Row())


def test_a_record_with_no_source_is_refused_by_index_and_nothing_of_it_is_echoed() -> None:
    with pytest.raises(Unprocessable) as refused:
        observations.validate([_record(source="   ")])

    message = str(refused.value)
    assert refused.value.code == "unprocessable", "the route answers this 422, not a conflict or a malformed body"
    assert "Record 0" in message, message
    assert "no source" in message, message
    assert MARKER not in message, "a refusal must not repeat what the record held"


def test_a_record_with_no_environment_is_refused_by_index_and_nothing_of_it_is_echoed() -> None:
    with pytest.raises(Unprocessable) as refused:
        observations.validate([_record(environment="")])

    message = str(refused.value)
    assert refused.value.code == "unprocessable", "the route answers this 422, not a conflict or a malformed body"
    assert "Record 0" in message, message
    assert "no environment" in message, message
    assert MARKER not in message, "a refusal must not repeat what the record held"


def test_an_asset_outside_the_project_is_refused_before_a_row_is_attempted() -> None:
    """``write`` re-reads the asset inside the caller's transaction; a missing one writes nothing and says only that."""
    conn = _Conn(asset_row=None)

    with pytest.raises(Unprocessable) as refused:
        observations.write(conn, project_id=uuid.uuid4(), asset_id=str(uuid.uuid4()), records=[_record()])

    assert refused.value.code == "unprocessable", "the route answers this 422, the same as a record it cannot read"
    assert str(refused.value) == "The asset does not exist in this project."

    assert len(conn.statements) == 1, "only the asset read ran"
    assert "INSERT" not in conn.statements[0]


def test_the_duplicate_key_becomes_a_conflict() -> None:
    """The natural key's unique violation is the one integrity failure that is a conflict rather than a fault."""
    duplicate = IntegrityError("INSERT", {}, Exception(
        'duplicate key value violates unique constraint "uq_imported_observations_project_asset_source_captured_at"'))
    conn = _Conn(asset_row=_Row(), insert_error=duplicate)

    with pytest.raises(Conflict) as raised:
        observations.write(conn, project_id=uuid.uuid4(), asset_id=str(uuid.uuid4()), records=[_record()])

    assert raised.value.code == "conflict", "a duplicate natural key is the 409 the route documents"
    assert str(raised.value) == ("An observation with this source and capture time is already imported for this asset.")


def test_a_constraint_that_is_not_the_duplicate_key_is_re_raised() -> None:
    """Any other integrity failure is the database's, not a conflict, and is not disguised as one."""
    other = IntegrityError("INSERT", {}, Exception(
        'new row violates check constraint "content_bytes_range"'))
    conn = _Conn(asset_row=_Row(), insert_error=other)

    with pytest.raises(IntegrityError) as raised:
        observations.write(conn, project_id=uuid.uuid4(), asset_id=str(uuid.uuid4()), records=[_record()])

    assert not isinstance(raised.value, Conflict)
    assert "content_bytes_range" in str(raised.value.orig)
