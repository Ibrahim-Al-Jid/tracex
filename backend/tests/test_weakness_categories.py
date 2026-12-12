"""A weakness record's category is a closed vocabulary, and its adjudication family has one source.

The record used to carry ``family``, and nothing read it: 48 of the 50 records named a different value from
``catalog/families.json``, because a category (configuration, injection, secrets) and an adjudication family (rule,
advisory, iac_setting) are different things. An author who edited the record to change how a weakness is judged saw no
effect at all.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from tracex.core.limits import repo_root
from tracex.deterministic import catalog
from tracex.deterministic.adjudicate import validation


def _root(tmp_path: Path, families: dict[str, str]) -> Path:
    engine = tmp_path / "catalog"
    engine.mkdir()
    shutil.copy(repo_root() / "catalog" / "languages.json", engine / "languages.json")
    (engine / "families.json").write_text(
        json.dumps({"version": "1", "families": {"rule": {}}, "weaknesses": families}), encoding="utf-8")
    return tmp_path


def _registry(**overrides: Any) -> catalog.Registry:
    record: dict[str, Any] = {"id": "WK-900", "name": "A weakness", "cwe": ["CWE-1"], "default_severity": "low",
                              "description": "What it is.", "category": "injection", "family": "rule",
                              "capability_refs": [], "rule_refs": [], "source_version": "1"}
    record.update(overrides)
    return catalog.Registry(weaknesses={"WK-900": record}, capabilities={}, tools={}, rules={})


def test_a_category_outside_the_vocabulary_is_refused(tmp_path: Path) -> None:
    reg = _registry(category="not-a-category")
    catalog.validate_catalog(reg, _root(tmp_path, {"WK-900": "rule"}))
    assert [error for error in reg.errors if "category" in error], reg.errors


def test_a_record_whose_family_the_generated_file_disagrees_with_is_refused(tmp_path: Path) -> None:
    """The record is the source and the file is generated from it, so a disagreement means the file is stale."""
    reg = _registry(family="advisory")
    catalog.validate_catalog(reg, _root(tmp_path, {"WK-900": "rule"}))
    assert [error for error in reg.errors if "regenerate the file" in error], reg.errors


def test_a_record_with_no_family_is_refused(tmp_path: Path) -> None:
    reg = _registry()
    del reg.weaknesses["WK-900"]["family"]
    catalog.validate_catalog(reg, _root(tmp_path, {"WK-900": "rule"}))
    assert [error for error in reg.errors if "no family" in error], reg.errors


def test_a_weakness_the_generated_file_does_not_name_is_refused(tmp_path: Path) -> None:
    reg = _registry()
    catalog.validate_catalog(reg, _root(tmp_path, {}))
    assert [error for error in reg.errors if "no entry in catalog/families.json" in error], reg.errors


def test_the_shipped_catalogue_names_a_category_and_the_family_it_is_judged_by() -> None:
    reg = catalog.require_valid(catalog.load_registry())
    assert all(wk["category"] in catalog.WEAKNESS_CATEGORIES for wk in reg.weaknesses.values())
    assert all(wk.get("family") for wk in reg.weaknesses.values())


def test_the_two_vocabularies_share_no_word() -> None:
    """A category is what a reader groups by, a family is how the weakness is judged, and no word may mean both.

    ``rule`` did: it was a family, and it was also a category on the two records whose family is ``rule``, so the closed
    set had been fitted to the data instead of the records being corrected. This is the test that would have said so.
    """
    shared = set(validation.FAMILY_PREDICATES_BY_FAMILY) & set(catalog.WEAKNESS_CATEGORIES)
    assert not shared, f"these words are both a category and a family: {sorted(shared)}"


def test_a_tree_with_no_families_file_still_validates_the_record_it_has(tmp_path: Path) -> None:
    """The catalogue reports the missing table and keeps going, so one broken file does not hide the record's own faults."""
    engine = tmp_path / "catalog"
    engine.mkdir()
    shutil.copy(repo_root() / "catalog" / "languages.json", engine / "languages.json")
    reg = _registry(category="not-a-category")
    catalog.validate_catalog(reg, tmp_path)
    assert [error for error in reg.errors if "families.json" in error], reg.errors
    assert [error for error in reg.errors if "category" in error], reg.errors
