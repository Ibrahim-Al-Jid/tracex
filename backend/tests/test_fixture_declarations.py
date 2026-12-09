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


def test_the_two_earned_kinds_are_kinds_the_loader_knows() -> None:
    """`fixed` and `near_miss` are what a state above `implemented` is earned with, so the loader has to accept them.

    A kind the loader rejects is a fixture nobody can declare, and a kind the suite never runs is a tree nobody looked
    at. The two lists are checked against each other in the suite, where the kinds it runs are named.
    """
    assert {"fixed", "near_miss"} <= set(FIXTURE_KINDS)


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
