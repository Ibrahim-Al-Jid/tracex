"""The taxonomies are data the registry joins through, and a weakness may not name a CWE the file does not hold.

Detection catalogue, step 0.5. The step fails if a capability names a CWE that is not in the file, so the first test here is that
none does, and the rest are the ways a file could be wrong while still parsing.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tracex.deterministic.catalog import Registry, load_registry, validate
from tracex.deterministic.taxonomy import (
    CWE_FILE,
    TAXONOMY_FILES,
    TOP25_FILE,
    TaxonomyUnavailable,
    taxonomies,
)

ROOT = Path(__file__).resolve().parents[2]


def test_every_cwe_a_weakness_names_is_in_the_taxonomy() -> None:
    known = taxonomies(ROOT)
    registry = load_registry(ROOT)
    named = {cwe_id for wk in registry.weaknesses.values() for cwe_id in wk.get("cwe", [])}
    assert named, "no weakness names a CWE, so this test proves nothing"
    assert sorted(cwe_id for cwe_id in named if not known.is_known_cwe(cwe_id)) == []


def test_every_taxonomy_names_its_source_and_the_day_it_was_read() -> None:
    for relative in TAXONOMY_FILES:
        document = json.loads((ROOT / relative).read_text(encoding="utf-8"))
        assert document["source"].startswith("https://"), relative
        assert document["retrieved"], relative
        assert document["entries"], relative


def test_the_top_25_ranks_are_contiguous_and_every_ranked_cwe_is_named() -> None:
    document = json.loads((ROOT / TOP25_FILE).read_text(encoding="utf-8"))
    names = {entry["id"] for entry in json.loads((ROOT / CWE_FILE).read_text(encoding="utf-8"))["entries"]}
    ranks = sorted(entry["rank"] for entry in document["entries"])
    assert ranks == list(range(1, 26))
    assert {entry["id"] for entry in document["entries"]} <= names


def test_a_tree_without_taxonomies_does_not_load(tmp_path: Path) -> None:
    with pytest.raises(TaxonomyUnavailable):
        taxonomies(tmp_path)


def test_a_weakness_naming_an_unknown_cwe_is_refused() -> None:
    registry = Registry()
    registry.weaknesses = {"WK-999": {"id": "WK-999", "cwe": ["CWE-999999"], "capability_refs": [], "rule_refs": []}}
    validate(registry, ROOT)
    assert any("CWE-999999" in error for error in registry.errors), registry.errors


def test_a_weakness_mapping_to_a_discouraged_cwe_is_refused() -> None:
    """CWE-311 is in the file, and the publisher still says it must not map a weakness. The file listing it is not enough."""
    registry = Registry()
    registry.weaknesses = {"WK-999": {"id": "WK-999", "cwe": ["CWE-311"], "capability_refs": [], "rule_refs": []}}
    validate(registry, ROOT)
    assert any("CWE-311" in error and "DISCOURAGED" in error for error in registry.errors), registry.errors


def test_a_weakness_mapping_to_a_limited_cwe_is_allowed() -> None:
    """CWE-522 may map a weakness in the situations the entry names, so the registry records the limit and does not refuse."""
    registry = Registry()
    registry.weaknesses = {"WK-999": {"id": "WK-999", "cwe": ["CWE-522"], "capability_refs": [], "rule_refs": []}}
    validate(registry, ROOT)
    assert not [error for error in registry.errors if "CWE-522" in error], registry.errors


def test_the_two_entries_that_carry_a_mapping_status_record_the_publisher_s_one() -> None:
    known = taxonomies(ROOT)
    assert known.mapping_of("CWE-311") == "discouraged"
    assert known.mapping_of("CWE-522") == "limited"
    assert known.mapping_of("CWE-312") is None


def test_a_mapping_status_outside_the_published_set_does_not_load(tmp_path: Path) -> None:
    for relative in TAXONOMY_FILES:
        source = ROOT / relative
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    document = json.loads((tmp_path / CWE_FILE).read_text(encoding="utf-8"))
    document["entries"][0]["vulnerability_mapping"] = "banned"
    (tmp_path / CWE_FILE).write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(TaxonomyUnavailable, match="not one of discouraged, limited"):
        taxonomies(tmp_path)
