"""The language vocabulary the scanner reads: extensions, and which languages are analysed as source.

``catalog/languages.json`` was already the answer to "may a model request contain this language". The inventory and
the scan plan asked the same file a different question - what language is this file, and is it source we analyse - and
answered it with a dict and a tuple written in Python. A language added to the vocabulary therefore appeared in a
snapshot's inventory or not depending on whether someone remembered to edit two modules.

These tests pin the two lists to the file, and pin the file's own failure modes, so a vocabulary that cannot be read
stops the service instead of quietly analysing nothing or analysing everything.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tracex.core.limits import repo_root
from tracex.modules.ingestion import snapshot
from tracex.modules.ingestion.languages import (
    ANALYSED_LANGUAGES,
    LANGUAGES_FILE,
    LanguagesUnavailable,
    languages,
)


def _tree(tmp_path: Path, document: object) -> Path:
    root = tmp_path
    (root / LANGUAGES_FILE.parent).mkdir(parents=True, exist_ok=True)
    (root / LANGUAGES_FILE).write_text(json.dumps(document), encoding="utf-8")
    return root


def _vocabulary(**records: dict[str, object]) -> dict[str, object]:
    return {"version": 1, "languages": records}


def test_a_language_the_file_adds_is_inventoried_without_a_code_change(tmp_path: Path) -> None:
    root = _tree(tmp_path, _vocabulary(go={"extensions": [".go"], "analysed": True}))
    read = languages(root)
    assert read.by_extension[".go"] == "go"
    assert read.analysed == frozenset({"go"})
    assert read.declared == ("go",)


def test_the_shipped_vocabulary_answers_for_the_inventory_and_the_plan() -> None:
    read = languages(repo_root())
    # The inventory's extension map is the file's, not a dict that happens to agree with it today.
    assert read.by_extension == snapshot.LANGUAGES
    assert read.analysed == frozenset({"javascript", "typescript", "python"})
    # json is read and inventoried, and handed to the deterministic tools, but it is not analysed as source.
    assert read.by_extension[".json"] == "json"
    assert "json" not in read.analysed


def test_a_missing_file_stops_the_service_instead_of_analysing_nothing(tmp_path: Path) -> None:
    with pytest.raises(LanguagesUnavailable, match=LANGUAGES_FILE.name):
        languages(tmp_path)


def test_a_file_that_is_not_json_is_an_error(tmp_path: Path) -> None:
    root = tmp_path
    (root / LANGUAGES_FILE.parent).mkdir(parents=True, exist_ok=True)
    (root / LANGUAGES_FILE).write_text("{not json", encoding="utf-8")
    with pytest.raises(LanguagesUnavailable, match="not valid JSON"):
        languages(root)


def test_a_language_that_records_no_flag_while_others_do_is_refused(tmp_path: Path) -> None:
    root = _tree(tmp_path, _vocabulary(python={"extensions": [".py"], "analysed": True},
                                       go={"extensions": [".go"]}))
    with pytest.raises(LanguagesUnavailable, match="go record no analysed flag"):
        languages(root)


def test_a_file_that_records_no_flag_at_all_keeps_the_built_in_set(tmp_path: Path) -> None:
    # The vocabulary landing before the flag is a real state of the file; it must not silently stop every scan.
    root = _tree(tmp_path, _vocabulary(javascript={"extensions": [".js"]}, python={"extensions": [".py"]}))
    read = languages(root)
    assert read.analysed == ANALYSED_LANGUAGES
    assert read.by_extension == {".js": "javascript", ".py": "python"}


def test_a_flag_that_is_not_a_boolean_is_refused(tmp_path: Path) -> None:
    root = _tree(tmp_path, _vocabulary(python={"extensions": [".py"], "analysed": "yes"}))
    with pytest.raises(LanguagesUnavailable, match="not a boolean"):
        languages(root)


def test_two_languages_cannot_claim_one_extension(tmp_path: Path) -> None:
    root = _tree(tmp_path, _vocabulary(python={"extensions": [".py"], "analysed": True},
                                       go={"extensions": [".py"], "analysed": True}))
    with pytest.raises(LanguagesUnavailable, match="claimed by python and go"):
        languages(root)


def test_an_extension_that_is_not_a_dotted_suffix_is_refused(tmp_path: Path) -> None:
    root = _tree(tmp_path, _vocabulary(python={"extensions": ["py"], "analysed": True}))
    with pytest.raises(LanguagesUnavailable, match="not a dotted suffix"):
        languages(root)


def test_an_empty_languages_block_is_refused(tmp_path: Path) -> None:
    root = _tree(tmp_path, {"version": 1, "languages": {}})
    with pytest.raises(LanguagesUnavailable, match="missing or empty"):
        languages(root)
