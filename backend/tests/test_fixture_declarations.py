"""A check's fixtures are its own: known kinds, inside its folder, and every one of them declared.

An unknown kind is a fixture nobody validates. A path that climbs out of the folder is a check reading another check's
tree, or a path outside the engine that happens to exist. A fixture directory the record does not name is a tree the
check was never proved against.
"""
from __future__ import annotations

import json
from pathlib import Path

from tests.rule_integrity_tree import tree

from tracex.deterministic.catalog import FIXTURE_KINDS, load_registry


def test_an_unknown_fixture_kind_is_an_error(tmp_path: Path) -> None:
    folder = tree(tmp_path)
    record = json.loads((folder / "check.json").read_text(encoding="utf-8"))
    record["fixtures"]["nearly"] = "fixtures/clean"
    (folder / "check.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    reg = load_registry(tmp_path)
    assert any("unknown fixture kind nearly" in e for e in reg.errors), reg.errors
    assert "partial" in FIXTURE_KINDS


def test_a_fixture_path_that_climbs_out_of_the_check_folder_is_an_error(tmp_path: Path) -> None:
    folder = tree(tmp_path)
    elsewhere = tmp_path / "catalog" / "checks" / "CAP-WK-001-other" / "fixtures" / "clean"
    elsewhere.mkdir(parents=True)
    (elsewhere / "app.js").write_text("const app = 2;\n", encoding="utf-8")
    record = json.loads((folder / "check.json").read_text(encoding="utf-8"))
    record["fixtures"]["clean"] = "../CAP-WK-001-other/fixtures/clean"
    (folder / "check.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    reg = load_registry(tmp_path)
    assert any("clean fixture" in e and "is outside the check folder" in e for e in reg.errors), reg.errors


def test_a_fixture_directory_the_record_does_not_declare_is_an_error(tmp_path: Path) -> None:
    """The message a person reads names the path they will go and look at, once.

    The path is folder-relative already, so the sentence must not prefix it again: "fixtures/fixtures/partial" sends
    the reader to a directory that does not exist. Pinned as the exact string, because a message is the thing a person
    reads at the moment they are already confused.
    """
    folder = tree(tmp_path)
    (folder / "fixtures" / "partial").mkdir()
    (folder / "fixtures" / "partial" / "app.js").write_text("const app = 3;\n", encoding="utf-8")
    reg = load_registry(tmp_path)
    assert reg.errors == ["CAP-WK-001-test: fixtures/partial is not declared in check.json"], reg.errors


def test_a_stray_file_in_the_fixtures_directory_is_an_error(tmp_path: Path) -> None:
    folder = tree(tmp_path)
    (folder / "fixtures" / "stray.txt").write_text("notes\n", encoding="utf-8")
    reg = load_registry(tmp_path)
    assert reg.errors == ["CAP-WK-001-test: fixtures/stray.txt is not declared in check.json"], reg.errors


def _shared_tree(root: Path, name: str = "dockerfile") -> Path:
    """The shared clean tree for a format, with one file in it."""
    tree_dir = root / "catalog" / "fixtures" / "clean" / name
    tree_dir.mkdir(parents=True)
    (tree_dir / "Dockerfile").write_text("FROM node:20.11.1\nUSER node\n", encoding="utf-8")
    return tree_dir


def _declare(folder: Path, kind: str, value: str) -> None:
    record = json.loads((folder / "check.json").read_text(encoding="utf-8"))
    record["fixtures"][kind] = value
    (folder / "check.json").write_text(json.dumps(record, indent=2), encoding="utf-8")


def test_a_clean_fixture_may_be_the_shared_clean_tree_for_its_format(tmp_path: Path) -> None:
    """Clean is the format's tree, not the check's own claim, so a capability points at it instead of copying it."""
    folder = tree(tmp_path)
    _shared_tree(tmp_path)
    (folder / "fixtures" / "clean" / "app.js").unlink()
    (folder / "fixtures" / "clean").rmdir()
    _declare(folder, "clean", "catalog/fixtures/clean/dockerfile")
    reg = load_registry(tmp_path)
    assert not [error for error in reg.errors if "clean" in error], reg.errors


def test_only_the_clean_fixture_may_be_the_shared_tree(tmp_path: Path) -> None:
    folder = tree(tmp_path)
    _shared_tree(tmp_path)
    _declare(folder, "positive", "catalog/fixtures/clean/dockerfile")
    reg = load_registry(tmp_path)
    assert any("positive fixture" in error and "is outside the check folder" in error for error in reg.errors), reg.errors


def test_a_clean_fixture_outside_the_folder_that_is_not_the_shared_tree_is_refused(tmp_path: Path) -> None:
    folder = tree(tmp_path)
    elsewhere = tmp_path / "catalog" / "fixtures" / "other" / "clean"
    elsewhere.mkdir(parents=True)
    (elsewhere / "app.js").write_text("const app = 4;\n", encoding="utf-8")
    _declare(folder, "clean", "catalog/fixtures/other/clean")
    reg = load_registry(tmp_path)
    assert any("clean fixture" in error and "is outside the check folder" in error for error in reg.errors), reg.errors


def test_a_shared_clean_tree_with_no_files_is_refused(tmp_path: Path) -> None:
    folder = tree(tmp_path)
    empty = tmp_path / "catalog" / "fixtures" / "clean" / "dockerfile"
    empty.mkdir(parents=True)
    (folder / "fixtures" / "clean" / "app.js").unlink()
    (folder / "fixtures" / "clean").rmdir()
    _declare(folder, "clean", "catalog/fixtures/clean/dockerfile")
    reg = load_registry(tmp_path)
    assert any("a shared clean tree with no files in it" in error for error in reg.errors), reg.errors
