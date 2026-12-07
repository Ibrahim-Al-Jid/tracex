"""The ecosystem vocabulary is data: engine/ecosystems.json decides which lockfiles exist, not a list in Python.

These tests hold the two halves together: the file the engine ships, the parsers that read what it names, and the
refusal to start on a vocabulary that cannot be read. They also hold the move itself: the lockfile reader may not name
a lockfile again.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tracex.core.limits import repo_root
from tracex.intelligence.tools.vocabulary import ECOSYSTEMS_FILE, VocabularyError, ecosystems
from tracex.modules.dependencies.lockfiles import PARSERS, is_lockfile

DOCUMENT = {
    "schema": 1,
    "dependency_keys": ["dependencies", "devDependencies"],
    "dependency_dirs": ["node_modules"],
    "ecosystems": [{"id": "npm", "lockfiles": [{"name": "package-lock.json", "format": "npm"}]},
                   {"id": "pypi", "lockfiles": [{"name": "requirements.txt", "format": "requirements"}]}],
}


def _tree(tmp_path: Path, document: object) -> Path:
    (tmp_path / ECOSYSTEMS_FILE.parent).mkdir(parents=True, exist_ok=True)
    (tmp_path / ECOSYSTEMS_FILE).write_text(
        document if isinstance(document, str) else json.dumps(document), encoding="utf-8")
    return tmp_path


def test_the_shipped_vocabulary_loads_and_owns_every_lockfile_once() -> None:
    vocabulary = ecosystems()
    assert vocabulary.lockfiles, "the engine ships no ecosystem"
    for ecosystem, names in vocabulary.lockfiles.items():
        assert names, ecosystem
        for name in names:
            assert vocabulary.ecosystem_of(name) == ecosystem, name
    assert len(set(vocabulary.supported)) == len(vocabulary.supported), "a lockfile name is in two ecosystems"
    assert vocabulary.dependency_keys and vocabulary.dependency_dirs


def test_every_format_the_data_names_has_a_parser_and_no_parser_is_orphaned() -> None:
    assert set(PARSERS) == set(ecosystems().formats.values())


def test_every_lockfile_the_engine_knows_is_recognised_outside_a_dependency_directory() -> None:
    for name in ecosystems().supported:
        assert is_lockfile(f"service/{name}"), name
        assert not is_lockfile(f"service/node_modules/{name}"), name


def test_an_ecosystem_the_data_adds_is_read_without_a_code_change(tmp_path: Path) -> None:
    document = dict(DOCUMENT, ecosystems=DOCUMENT["ecosystems"]
                    + [{"id": "bun", "lockfiles": [{"name": "bun.lockb", "format": "bun"}]}])
    vocabulary = ecosystems(_tree(tmp_path, document))
    assert vocabulary.ecosystem_of("bun.lockb") == "bun"
    assert vocabulary.format_of("bun.lockb") == "bun"
    assert "bun.lockb" in vocabulary.supported


def test_the_digest_changes_when_the_vocabulary_changes(tmp_path: Path) -> None:
    first = ecosystems(_tree(tmp_path, DOCUMENT))
    document = dict(DOCUMENT, dependency_dirs=["node_modules", ".pnpm"])
    assert ecosystems(_tree(tmp_path, document)).digest() != first.digest()


@pytest.mark.parametrize("document", [
    "{not json",
    json.dumps({"dependency_keys": [], "dependency_dirs": []}),  # no ecosystems at all
    json.dumps({"ecosystems": [{"id": "npm"}]}),  # an ecosystem with no lockfile
    json.dumps({"ecosystems": [{"id": "npm", "lockfiles": [{"name": "yarn.lock", "format": "yarn"}]},
                               {"id": "yarn", "lockfiles": [{"name": "yarn.lock", "format": "yarn"}]}]}),  # one name, two owners
    json.dumps({"ecosystems": [{"id": "npm", "lockfiles": [{"name": "package-lock.json"}]}]}),  # no format
    json.dumps({"ecosystems": [{"id": "npm", "lockfiles": [{"name": "package-lock.json", "format": "npm"}]}],
                "dependency_keys": "dependencies"}),
])
def test_a_vocabulary_that_cannot_be_read_stops_the_load(tmp_path: Path, document: str) -> None:
    with pytest.raises(VocabularyError):
        ecosystems(_tree(tmp_path, document))


def test_a_tree_with_no_vocabulary_file_stops_the_load(tmp_path: Path) -> None:
    with pytest.raises(VocabularyError):
        ecosystems(tmp_path)


def test_the_lockfile_reader_names_no_lockfile() -> None:
    """The move is only done if the list is gone: a name back in the reader would shadow the data file silently."""
    source = (repo_root() / "backend" / "src" / "tracex" / "modules" / "dependencies" / "lockfiles.py").read_text()
    for name in ecosystems().supported:
        assert name not in source, f"{name} is named in lockfiles.py again"
