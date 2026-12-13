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


def test_a_driver_that_spells_the_code_pgcode_is_read_the_same_way() -> None:
    # psycopg2 puts the SQLSTATE on the exception as `pgcode` and keeps the constraint in its own `diag`. Reading only
    # `diag.sqlstate` - the attribute psycopg3 uses - answered None for every unique violation on that driver, so the
    # username clash it is meant to turn into a field error became a 500. The stand-in below is that driver's shape.
    orig = SimpleNamespace(pgcode="23505", diag=SimpleNamespace(constraint_name="uq_accounts_username"))
    error = IntegrityError("INSERT", {}, orig)  # type: ignore[arg-type]
    assert unique_violation(error) == "uq_accounts_username"


def test_a_driver_that_raises_with_the_code_and_the_name_on_the_error_is_read_the_same_way() -> None:
    # asyncpg raises with both on the exception and no `diag` at all.
    orig = SimpleNamespace(sqlstate="23505", constraint_name="uq_reports_project_ordinal")
    error = IntegrityError("INSERT", {}, orig)  # type: ignore[arg-type]
    assert unique_violation(error) == "uq_reports_project_ordinal"


def test_another_drivers_non_unique_violation_still_names_nothing() -> None:
    assert unique_violation(IntegrityError("INSERT", {}, SimpleNamespace(pgcode="23503"))) is None  # type: ignore[arg-type]


def test_an_error_without_diagnostics_names_nothing() -> None:
    assert unique_violation(IntegrityError("INSERT", {}, Exception("plain"))) is None
    assert unique_violation(ValueError("not a database error")) is None
