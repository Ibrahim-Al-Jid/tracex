"""One source for the report schema version: the body's string, and the number the row stores.

The body says ``report-3`` and the ``reports`` row stores 3. When the two were written down separately, a change to one
left the other behind, and a report whose row disagreed with its body is exactly what a reader would take as evidence
that the body was not the published one.
"""

from __future__ import annotations

import pytest

from tracex.engine.stages import publish
from tracex.modules.reviews import projection


def test_the_row_number_is_derived_from_the_body_string(monkeypatch: pytest.MonkeyPatch) -> None:
    assert projection.schema_number() == 3
    monkeypatch.setattr(projection, "REPORT_SCHEMA", "report-7")
    assert projection.schema_number() == 7


def test_a_schema_string_without_a_number_is_refused() -> None:
    with pytest.raises(ValueError):
        projection.schema_number("report")


def test_publish_keeps_no_second_copy_of_the_version() -> None:
    """The publish step reads the number from the projection; it does not carry one of its own."""
    assert publish.projection is projection
    assert not hasattr(publish, "REPORT_SCHEMA_VERSION")
