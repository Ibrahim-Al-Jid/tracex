"""The validation families: which family a weakness uses, and where that answer lives.

The mapping is data (``engine/families.json``) and the predicates are code (``modules/validation/policy.py``). These
tests keep the two in step. The shipped file must parse, must name only families that have predicates, and must agree
with the built-in table the module falls back to, so a tree without the file cannot decide differently from one with
it. The other half is the "done means" line: every weakness record has a family entry or an explicit ``none``, and a
test fails when one is missing.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tracex.modules.validation import policy

ROOT = Path(__file__).resolve().parents[2]
WEAKNESSES = ROOT / "knowledge" / "weaknesses"


def _records() -> dict[str, dict]:
    return {json.loads(p.read_text())["id"]: json.loads(p.read_text()) for p in sorted(WEAKNESSES.glob("*.json"))}


def _write(root: Path, doc: dict | str) -> Path:
    path = root / policy.FAMILIES_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(doc if isinstance(doc, str) else json.dumps(doc))
    return path


def test_the_shipped_file_parses_and_reports_no_errors() -> None:
    assert policy.FAMILIES.errors == ()
    assert policy.FAMILIES.mapping


def test_the_shipped_file_says_what_the_built_in_table_says() -> None:
    # The fallback exists for a tree without the file. If the two disagree, one of them is wrong, and a tree without
    # the file would decide differently from one with it.
    assert policy.FAMILIES.mapping == policy.BUILTIN_FAMILIES


def test_every_weakness_record_has_a_family_or_an_explicit_none() -> None:
    records = _records()
    assert records
    missing = sorted(set(records) - set(policy.FAMILIES.mapping))
    assert not missing, "every weakness needs an entry in engine/families.json: " + repr(missing)
    stale = sorted(set(policy.FAMILIES.mapping) - set(records))
    assert not stale, "engine/families.json names a weakness with no record: " + repr(stale)


def test_a_tree_without_the_file_gets_the_built_in_table(tmp_path: Path) -> None:
    families = policy.load_families(tmp_path)
    assert families.errors == ()
    assert families.mapping == policy.BUILTIN_FAMILIES


def test_a_file_that_is_not_json_is_an_error_not_a_silent_fallback(tmp_path: Path) -> None:
    _write(tmp_path, "{not json")
    families = policy.load_families(tmp_path)
    assert families.errors and policy.FAMILIES_FILE.name in families.errors[0]


def test_a_family_with_no_predicates_in_code_is_an_error(tmp_path: Path) -> None:
    _write(tmp_path, {"families": {"rule": "r", "vibes": "v"}, "weaknesses": {"WK-001": "rule"}})
    families = policy.load_families(tmp_path)
    assert any("vibes" in e for e in families.errors), families.errors


def test_a_weakness_naming_a_family_the_file_does_not_declare_is_an_error(tmp_path: Path) -> None:
    _write(tmp_path, {"families": {"rule": "r"}, "weaknesses": {"WK-001": "advisory"}})
    families = policy.load_families(tmp_path)
    assert any("WK-001" in e and "advisory" in e for e in families.errors), families.errors


def test_a_file_with_no_weaknesses_block_is_an_error(tmp_path: Path) -> None:
    _write(tmp_path, {"families": {"rule": "r"}})
    families = policy.load_families(tmp_path)
    assert any("no weaknesses block" in e for e in families.errors), families.errors


def test_an_error_keeps_the_built_in_table_rather_than_half_the_file(tmp_path: Path) -> None:
    _write(tmp_path, {"families": {"rule": "r"}, "weaknesses": {"WK-001": "rule", "WK-002": "nonsense"}})
    families = policy.load_families(tmp_path)
    assert families.errors
    assert families.mapping == policy.BUILTIN_FAMILIES


@pytest.mark.parametrize("family", ["rule", "advisory", "none"])
def test_every_declared_family_has_a_predicate_entry(family: str) -> None:
    assert family in policy.FAMILY_PREDICATES_BY_FAMILY
