"""The Trivy concept map, the register of check ids the pinned bundle carries, and the refusals between them (step 1.3).

A check id typed by hand is a label with nothing behind it, so the ids a concept ships are checked against a register
generated from the pinned binary. These tests pin the refusals: no register, an empty one, one from another version, one
without provenance, an id the register does not hold, a concept with no id and a concept without its four fixture lines.
They also pin the register's bytes: regenerating the same checks at the same version has to give the committed file back
exactly, so a hand edit shows up as a difference rather than passing unnoticed.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tracex.core.limits import repo_root
from tracex.deterministic.trivy_checks import (
    CONCEPTS_FILE,
    Check,
    TrivyChecksUnavailable,
    read_concepts,
    read_register,
    register_path,
    render_register,
)

VERSION = "0.77.0"
DIGEST = "c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6"
PRODUCED_BY = "trivy config --include-deprecated-checks --format json"
CONCEPTS = json.loads((repo_root() / CONCEPTS_FILE).read_text(encoding="utf-8"))


def _text(checks: list[tuple[str, str]] | None = None, **override: str) -> str:
    fields = {"version": VERSION, "digest": DIGEST, "generated": "2026-12-10", "produced_by": PRODUCED_BY}
    fields.update(override)
    return render_register(fields["version"], fields["digest"], fields["generated"], fields["produced_by"],
                           [Check(i, t) for i, t in ([("AVD-DS-0001", "Image tag is missing or latest")] if checks is None else checks)])


def _tree(tmp_path: Path, *, checks: list[tuple[str, str]] | None = None, ids: list[str] | None = None,
          **override: str) -> Path:
    """A tree holding the shipped concept map and a register built here, at the version the concept map names."""
    (tmp_path / CONCEPTS_FILE).parent.mkdir(parents=True, exist_ok=True)
    document = json.loads((repo_root() / CONCEPTS_FILE).read_text(encoding="utf-8"))
    for entry in document["concepts"]:
        entry["checks"] = ids if ids is not None else ["AVD-DS-0001"]
    (tmp_path / CONCEPTS_FILE).write_text(json.dumps(document), encoding="utf-8")
    path = tmp_path / register_path(VERSION)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_text(checks, **override), encoding="utf-8")
    return tmp_path


def test_the_concept_map_names_the_eight_concepts_their_weaknesses_and_their_fixture_lines() -> None:
    concepts = {entry["concept"]: entry for entry in CONCEPTS["concepts"]}
    assert set(concepts) == {"IMG-UNPINNED-BASE", "IMG-ADD-REMOTE", "IMG-FETCH-EXECUTE", "IMG-SECRET-ENV",
                             "TF-OPEN-INGRESS", "TF-UNENCRYPTED-STORAGE", "K8S-PRIVILEGED", "K8S-TOKEN-AUTOMOUNT"}
    assert {entry["weakness_id"] for entry in concepts.values()} == {f"WK-{n:03d}" for n in range(27, 35)}
    assert all(set(entry["fixtures"]) == {"positive", "clean", "fixed", "near_miss"} for entry in concepts.values())
    assert CONCEPTS["tool_version"] == VERSION


def test_the_unencrypted_storage_concept_names_the_specific_cwe_and_says_why_not_the_class() -> None:
    concept = {entry["concept"]: entry for entry in CONCEPTS["concepts"]}["TF-UNENCRYPTED-STORAGE"]
    assert concept["cwe"] == "CWE-312"
    assert "DISCOURAGED" in concept["cwe_note"]


def _register_is_committed() -> bool:
    return (repo_root() / register_path(VERSION)).exists()


@pytest.mark.skipif(not _register_is_committed(),
                    reason="the register has not been generated from the pinned binary on this machine yet")
def test_the_committed_register_is_exactly_what_the_generator_writes() -> None:
    """Byte identity: regenerating the same checks at the same version gives the committed file back, unchanged."""
    committed = (repo_root() / register_path(VERSION)).read_text(encoding="utf-8")
    document = json.loads(committed)
    regenerated = render_register(document["version"], document["digest"], document["generated"],
                                  document["produced_by"], [Check(e["id"], e["title"]) for e in document["checks"]])
    assert regenerated == committed


@pytest.mark.skipif(not _register_is_committed(),
                    reason="the register has not been generated from the pinned binary on this machine yet")
def test_the_shipped_concept_map_loads_against_the_shipped_register() -> None:
    register = read_register(repo_root(), VERSION)
    concepts = read_concepts(repo_root())
    assert set(concepts.concepts) == {entry["concept"] for entry in CONCEPTS["concepts"]}
    for concept in concepts.concepts.values():
        assert all(register.holds(check_id) for check_id in concept.checks)


def test_a_concept_map_whose_ids_the_register_holds_loads(tmp_path: Path) -> None:
    concepts = read_concepts(_tree(tmp_path))
    assert concepts.concepts["IMG-UNPINNED-BASE"].checks == ("AVD-DS-0001",)


def test_an_id_the_register_does_not_hold_is_refused(tmp_path: Path) -> None:
    with pytest.raises(TrivyChecksUnavailable, match="is not a check id the 0.77.0 register holds"):
        read_concepts(_tree(tmp_path, ids=["AVD-DS-9999"]))


def test_a_concept_with_no_check_id_is_refused(tmp_path: Path) -> None:
    with pytest.raises(TrivyChecksUnavailable, match="ships no check id"):
        read_concepts(_tree(tmp_path, ids=[]))


def test_a_concept_without_its_four_fixture_lines_is_refused(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    document = json.loads((root / CONCEPTS_FILE).read_text(encoding="utf-8"))
    del document["concepts"][0]["fixtures"]["near_miss"]
    (root / CONCEPTS_FILE).write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(TrivyChecksUnavailable, match="four fixture lines"):
        read_concepts(root)


@pytest.mark.parametrize(("override", "message"), [
    ({"checks": []}, "holds no check ids"),
    ({"digest": "not-a-digest"}, "not the sha256 of the pinned trivy release"),
    ({"generated": "10 December 2026"}, "not a YYYY-MM-DD date"),
    ({"produced_by": ""}, "provenance is unknown"),
    ({"version": "0.76.0"}, "was generated from trivy"),
])
def test_a_register_that_cannot_be_verified_is_refused(tmp_path: Path, override: dict, message: str) -> None:
    with pytest.raises(TrivyChecksUnavailable, match=message):
        read_concepts(_tree(tmp_path, **override))


def test_a_missing_register_is_refused_rather_than_read_as_nothing_to_check(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    (root / register_path(VERSION)).unlink()
    with pytest.raises(TrivyChecksUnavailable, match="the pinned bundle's register is missing"):
        read_concepts(root)


def test_a_register_that_lists_an_id_twice_is_refused(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    document = json.loads((root / register_path(VERSION)).read_text(encoding="utf-8"))
    document["checks"].append(dict(document["checks"][0]))
    document["check_count"] = 2
    (root / register_path(VERSION)).write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(TrivyChecksUnavailable, match="is listed twice"):
        read_register(root, VERSION)


def test_a_register_whose_count_does_not_match_its_entries_is_refused(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    document = json.loads((root / register_path(VERSION)).read_text(encoding="utf-8"))
    document["check_count"] = 4
    (root / register_path(VERSION)).write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(TrivyChecksUnavailable, match="check_count is 4"):
        read_register(root, VERSION)


def test_a_hand_edited_register_is_not_byte_identical_to_what_the_generator_writes(tmp_path: Path) -> None:
    """The property the committed-file test relies on: a reformatted register no longer matches its own regeneration."""
    path = tmp_path / register_path(VERSION)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_text().replace("\n  ", "\n    "), encoding="utf-8")
    document = json.loads(path.read_text(encoding="utf-8"))
    regenerated = render_register(document["version"], document["digest"], document["generated"],
                                  document["produced_by"], [Check(e["id"], e["title"]) for e in document["checks"]])
    assert regenerated != path.read_text(encoding="utf-8")
