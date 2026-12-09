"""Which languages a model request may contain, and where that answer lives.

``scope.py`` is the one door between a snapshot and a model request. Which languages may pass it used to be a constant
in the module. It is now the ``model_visible`` flag on a language in ``catalog/languages.json``, with the constant kept
as the answer for a tree that does not carry the file, or carries it before the flag lands. These tests pin both halves:
the data path, and one answer per language, so no language becomes visible to a model by accident.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tracex.intelligence.models import scope
from tracex.intelligence.models.scope import (
    MODEL_LANGUAGES,
    UNSUPPORTED_LANGUAGE,
    load_model_languages,
    plan_files,
)
from tracex.modules.ingestion.snapshot import SnapshotFile


def _file(path: str, language: str) -> SnapshotFile:
    return SnapshotFile(path, "0" * 64, 10, language)


def _excluded(*files: SnapshotFile) -> dict[str, str]:
    return {e.path: e.reason for e in plan_files(files, 1024, share_code=True).excluded}


def _write(root: Path, doc: dict | str) -> Path:
    path = root / scope.LANGUAGES_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(doc if isinstance(doc, str) else json.dumps(doc))
    return path


# --- the data path

def test_a_tree_without_the_vocabulary_refuses_to_start(tmp_path: Path) -> None:
    """The scope is data: a tree that cannot say which languages a model may read does not start on a guess."""
    with pytest.raises(scope.ModelLanguagesUnavailable, match=scope.LANGUAGES_FILE.name):
        load_model_languages(tmp_path)


def test_the_flag_on_each_language_is_the_answer(tmp_path: Path) -> None:
    _write(tmp_path, {"languages": {
        "javascript": {"model_visible": True},
        "typescript": {"model_visible": True},
        "python": {"model_visible": False},
        "go": {"model_visible": False},
    }})
    answer = load_model_languages(tmp_path)
    assert answer.allowed == frozenset({"javascript", "typescript"})


def test_a_vocabulary_without_the_flag_yet_keeps_the_built_in_set(tmp_path: Path) -> None:
    _write(tmp_path, {"languages": {"javascript": {"extensions": [".js"], "parser": "tree-sitter"},
                                    "go": {"extensions": [".go"], "parser": "tree-sitter"}}})
    answer = load_model_languages(tmp_path)
    assert answer.allowed == MODEL_LANGUAGES


def test_a_language_with_no_flag_is_refused_when_others_record_one(tmp_path: Path) -> None:
    """The file cannot widen the scope by leaving a flag out: no flag is not a yes."""
    _write(tmp_path, {"languages": {"javascript": {"model_visible": True},
                                    "python": {"extensions": [".py"]}}})
    answer = load_model_languages(tmp_path)
    assert answer.allowed == frozenset({"javascript"})


def test_a_flag_that_is_not_a_boolean_refuses_to_start(tmp_path: Path) -> None:
    _write(tmp_path, {"languages": {"javascript": {"model_visible": True}, "python": {"model_visible": "yes"}}})
    with pytest.raises(scope.ModelLanguagesUnavailable, match="python"):
        load_model_languages(tmp_path)


def test_a_broken_vocabulary_file_refuses_to_start(tmp_path: Path) -> None:
    _write(tmp_path, "{not json")
    with pytest.raises(scope.ModelLanguagesUnavailable, match=scope.LANGUAGES_FILE.name):
        load_model_languages(tmp_path)


def test_a_vocabulary_with_no_languages_block_refuses_to_start(tmp_path: Path) -> None:
    _write(tmp_path, {"version": 1})
    with pytest.raises(scope.ModelLanguagesUnavailable, match="no languages block"):
        load_model_languages(tmp_path)


def test_a_record_that_is_not_an_object_is_an_error_not_a_silent_skip(tmp_path: Path) -> None:
    _write(tmp_path, {"languages": {"javascript": {"model_visible": True}, "go": "tree-sitter"}})
    with pytest.raises(scope.ModelLanguagesUnavailable, match="go is not a record"):
        load_model_languages(tmp_path)


def test_the_shipped_vocabulary_is_what_the_model_scope_reads() -> None:
    # This is the test that says which languages the tree actually ships as readable by a model.
    assert scope.MODEL_SCOPE.allowed == frozenset({"javascript", "typescript", "python"})


# --- one answer per language

def test_javascript_is_visible_to_a_model() -> None:
    assert _excluded(_file("app.js", "javascript")) == {}


def test_typescript_is_visible_to_a_model() -> None:
    assert _excluded(_file("app.ts", "typescript")) == {}


def test_python_is_visible_to_a_model() -> None:
    assert _excluded(_file("app.py", "python")) == {}


@pytest.mark.parametrize("language,visible", [
    ("javascript", True), ("typescript", True), ("python", True), ("json", False),
])
def test_each_language_in_the_vocabulary_answers_by_its_flag(language: str, visible: bool) -> None:
    """One answer per language in the shipped file, so a flag changed by accident shows up here."""
    expected = {} if visible else {"file.data": UNSUPPORTED_LANGUAGE}
    assert _excluded(_file("file.data", language)) == expected


def test_go_is_not_visible_to_a_model() -> None:
    assert _excluded(_file("main.go", "go")) == {"main.go": UNSUPPORTED_LANGUAGE}


@pytest.mark.parametrize("language", ["json", "text", "toml", "unknown", ""])
def test_a_language_nobody_vetted_is_not_visible(language: str) -> None:
    assert _excluded(_file("file.data", language)) == {"file.data": UNSUPPORTED_LANGUAGE}


def test_nothing_in_the_request_path_can_widen_the_set(monkeypatch: pytest.MonkeyPatch) -> None:
    """The data decides, not a caller: nothing in the request path can widen the set."""
    monkeypatch.setattr(scope, "MODEL_SCOPE", scope.ModelLanguages(frozenset({"python"})))
    assert _excluded(_file("app.py", "python"), _file("app.js", "javascript")) == {
        "app.js": UNSUPPORTED_LANGUAGE}
