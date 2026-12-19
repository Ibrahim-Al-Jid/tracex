"""The licence register: every rule file has a row, and no row ships terms the catalogue does not accept (step 1.2).

The register is the file that says, next to a rule rather than in a tool definition, what licence the rule arrives under
and what the report has to say about it. These tests pin the three refusals the step exists for, the coverage in both
directions, and the data line each family produces.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from tests.rule_integrity_tree import licence_row, tree

from tracex.core.limits import repo_root
from tracex.deterministic.catalog import load_registry
from tracex.deterministic.licence import (
    LicenceError,
    Row,
    attribution_lines,
    data_line,
    load_register,
    read_register,
)


def _row(**extra: object) -> Row:
    base = {"rule_file": "catalog/checks/X/rules/r.yml", "source": "Some Project 1.0", "source_url": "https://x",
            "licence": "MIT", "family": "permissive", "modified": False, "ships": True, "notice": None,
            "reviewed_by": "reviewer", "reviewed_at": "2026-12-10"}
    base.update(extra)
    return Row(**base)  # type: ignore[arg-type]


def test_the_shipped_register_covers_every_rule_file_and_the_registry_accepts_it() -> None:
    rows, errors = read_register(repo_root())
    assert errors == [], errors
    assert len(rows) == 43  # 18 rule files before the detection catalogue; the eleven checks add their own .trivyignore, and 1.4's
    # four secret checks add their own gitleaks.toml, sorted(rows)
    assert load_registry().errors == []
    for path, row in rows.items():
        assert row.ships and row.family == "first_party", path


def test_a_rule_file_with_no_row_is_refused(tmp_path: Path) -> None:
    tree(tmp_path, licence_rows=[licence_row("catalog/checks/CAP-WK-001-test/rules/test-rule.yml")])
    errors = load_registry(tmp_path).errors
    assert any("gitleaks.toml is a rule file with no licence row" in e for e in errors), errors


def test_a_row_for_a_file_that_is_not_a_rule_file_is_refused(tmp_path: Path) -> None:
    tree(tmp_path, licence_rows=[
        licence_row("catalog/checks/CAP-WK-001-test/rules/test-rule.yml"),
        licence_row("catalog/checks/CAP-WK-001-test/rules/gitleaks.toml"),
        licence_row("catalog/checks/CAP-WK-001-test/rules/removed.yml")])
    errors = load_registry(tmp_path).errors
    assert any("removed.yml has a licence row and is not a rule file" in e for e in errors), errors


@pytest.mark.parametrize(("row", "expected"), [
    (licence_row("catalog/checks/CAP-WK-001-test/rules/gitleaks.toml", licence="unknown"),
     "ships with licence unknown"),
    (licence_row("catalog/checks/CAP-WK-001-test/rules/gitleaks.toml", licence="GPL-3.0-only", family="copyleft"),
     "whose family is copyleft"),
])
def test_terms_the_catalogue_does_not_accept_are_refused(tmp_path: Path, row: dict, expected: str) -> None:
    tree(tmp_path, licence_rows=[licence_row("catalog/checks/CAP-WK-001-test/rules/test-rule.yml"), row])
    errors = load_registry(tmp_path).errors
    assert any(expected in e for e in errors), errors


def test_first_party_is_refused_when_the_row_names_a_source_that_is_not_this_repository(tmp_path: Path) -> None:
    """The family is a claim that this repository wrote the rule, so the row has to say so by naming the tree root."""
    tree(tmp_path, licence_rows=[
        licence_row("catalog/checks/CAP-WK-001-test/rules/test-rule.yml"),
        licence_row("catalog/checks/CAP-WK-001-test/rules/gitleaks.toml",
                    source="https://github.com/someone/some-rules")])
    errors = load_registry(tmp_path).errors
    assert any("is first_party and names source" in e and "not this repository" in e for e in errors), errors


def test_copyleft_is_accepted_when_the_rule_does_not_ship(tmp_path: Path) -> None:
    tree(tmp_path, licence_rows=[
        licence_row("catalog/checks/CAP-WK-001-test/rules/test-rule.yml"),
        licence_row("catalog/checks/CAP-WK-001-test/rules/gitleaks.toml", licence="GPL-3.0-only", family="copyleft",
                    ships=False)])
    assert load_registry(tmp_path).errors == []


def test_a_register_that_cannot_be_read_stops_the_load(tmp_path: Path) -> None:
    folder = tree(tmp_path)
    (folder.parents[1] / "licence.json").unlink()
    with pytest.raises(LicenceError):
        load_register(tmp_path)


@pytest.mark.parametrize(("row", "line"), [
    (_row(), "Rules from Some Project 1.0, MIT."),
    (_row(licence="Apache-2.0", notice="NOTICE: (c) Some Project."),
     "Rules from Some Project 1.0, Apache-2.0. NOTICE: (c) Some Project."),
    (_row(licence="MPL-2.0", family="weak_copyleft"), "Rules from Some Project 1.0, MPL-2.0; the rule text is unmodified."),
    (_row(licence="MPL-2.0", family="weak_copyleft", modified=True),
     "Rules from Some Project 1.0, MPL-2.0; the rule text is modified."),
    (_row(licence="CC0-1.0", family="public_domain"), "Rules from Some Project 1.0, public domain."),
    (_row(family="first_party"), None),
    (_row(licence="GPL-3.0-only", family="copyleft"), None),
    (_row(ships=False), None),
])
def test_the_data_line_a_family_produces(row: Row, line: str | None) -> None:
    assert data_line(row) == line


def test_the_shipped_register_needs_no_data_line_because_every_rule_is_ours() -> None:
    assert attribution_lines(repo_root()) == ()
