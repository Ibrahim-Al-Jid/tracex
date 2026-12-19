"""The language vocabulary the scanner reads: extensions, and which languages are analysed as source.

``catalog/languages.json`` was already the answer to "may a model request contain this language". The inventory and
the scan plan asked the same file a different question - what language is this file, and is it source we analyse - and
answered it with a dict and a tuple written in Python. A language added to the vocabulary therefore appeared in a
snapshot's inventory or not depending on whether someone remembered to edit two modules.

These tests pin the two lists to the file, and pin the file's own failure modes, so a vocabulary that cannot be read
stops the service instead of quietly analysing nothing or analysing everything.

Detection catalogue, step 0.7 adds the other half: the file is the only place a token can be defined, the registry refuses a check
record that declares one it does not name, and the sentinel a whole-tree scanner is routed by (``any``) is a named
entry rather than a free string. The four tokens the records used to declare without an entry - ``text``, ``toml``,
``dockerfile`` and ``any`` - are entries now, so no record points at nothing.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from tests.rule_integrity_tree import tree

from tracex.core.limits import repo_root
from tracex.deterministic.catalog import load_registry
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


# --- the sentinel, and the tokens a record may declare (detection catalogue, step 0.7) ----------------------------------------


def test_the_sentinel_is_a_named_entry_that_claims_no_extension(tmp_path: Path) -> None:
    root = _tree(tmp_path, _vocabulary(javascript={"extensions": [".js"], "analysed": True},
                                       any={"sentinel": True, "analysed": False}))
    read = languages(root)
    assert read.sentinels == frozenset({"any"})
    assert read.is_declared("any") is True
    assert ".js" in read.by_extension and len(read.by_extension) == 1


def test_a_sentinel_that_claims_an_extension_is_refused(tmp_path: Path) -> None:
    root = _tree(tmp_path, _vocabulary(any={"sentinel": True, "extensions": [".x"], "analysed": False}))
    with pytest.raises(LanguagesUnavailable, match="sentinel, so it cannot claim extensions"):
        languages(root)


def test_a_sentinel_cannot_be_analysed_as_source(tmp_path: Path) -> None:
    root = _tree(tmp_path, _vocabulary(any={"sentinel": True, "analysed": True}))
    with pytest.raises(LanguagesUnavailable, match="sentinel, not a language"):
        languages(root)


def test_a_sentinel_that_is_not_a_boolean_is_refused(tmp_path: Path) -> None:
    root = _tree(tmp_path, _vocabulary(any={"sentinel": "yes", "analysed": False}))
    with pytest.raises(LanguagesUnavailable, match="not a boolean"):
        languages(root)


def test_the_shipped_vocabulary_names_every_token_the_records_declare() -> None:
    """The gate in one line: no record points at a token the vocabulary does not define."""
    read = languages(repo_root())
    registry = load_registry()
    assert registry.errors == [], registry.errors
    declared = {token for cap in registry.capabilities.values() for token in cap["languages"]}
    unknown = sorted(declared - set(read.declared))
    assert not unknown, f"records declare tokens {unknown}, which {LANGUAGES_FILE.as_posix()} does not name"
    # The seven records this step was written for are named here, so a regression shows up as a missing token.
    assert {"text", "toml", "dockerfile"} <= set(read.declared)
    assert read.sentinels == {"any"}


def test_the_formats_are_declared_as_read_but_not_analysed() -> None:
    """A lockfile, a TOML file and a Dockerfile are read and handed to the tools; none of them is source."""
    read = languages(repo_root())
    for token, extension in (("text", ".txt"), ("toml", ".toml"), ("dockerfile", ".dockerfile")):
        assert read.by_extension[extension] == token
        assert token not in read.analysed


def test_the_registry_refuses_a_language_token_the_vocabulary_does_not_name(tmp_path: Path) -> None:
    folder = tree(tmp_path)
    record = json.loads((folder / "check.json").read_text(encoding="utf-8"))
    record["languages"] = ["javascript", "golang"]
    (folder / "check.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    reg = load_registry(tmp_path)
    assert any("declares language 'golang', which catalog/languages.json does not name" in e for e in reg.errors), \
        reg.errors


def test_the_registry_refuses_a_record_when_the_vocabulary_is_missing(tmp_path: Path) -> None:
    """A tree that carries records but no vocabulary cannot be checked, so it is an error rather than a pass."""
    folder = tree(tmp_path)
    (tmp_path / LANGUAGES_FILE).unlink()
    reg = load_registry(tmp_path)
    assert any("the language vocabulary cannot be read" in e for e in reg.errors), reg.errors
    assert folder.is_dir()
