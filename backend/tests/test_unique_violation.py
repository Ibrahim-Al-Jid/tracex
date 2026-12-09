"""One reader of a unique violation's constraint name (core/constraints.py)."""

from __future__ import annotations

from types import SimpleNamespace

from sqlalchemy.exc import IntegrityError

from tracex.core.constraints import unique_violation


def _error(sqlstate: str | None, constraint: object) -> IntegrityError:
    diag = SimpleNamespace(sqlstate=sqlstate, constraint_name=constraint)
    return IntegrityError("INSERT", {}, SimpleNamespace(diag=diag))  # type: ignore[arg-type]


def test_a_unique_violation_names_its_constraint() -> None:
    assert unique_violation(_error("23505", "uq_accounts_username")) == "uq_accounts_username"


def test_another_integrity_error_names_nothing() -> None:
    # 23503 is a foreign-key violation, 23502 a not-null violation: neither is a unique violation
    assert unique_violation(_error("23503", "fk_x")) is None
    assert unique_violation(_error("23502", "uq_accounts_username")) is None


def test_a_unique_violation_without_a_name_names_nothing() -> None:
    assert unique_violation(_error("23505", None)) is None


def test_an_error_without_diagnostics_names_nothing() -> None:
    assert unique_violation(IntegrityError("INSERT", {}, Exception("plain"))) is None
    assert unique_violation(ValueError("not a database error")) is None
