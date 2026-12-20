"""scripts/generate_tree_facts.py generates the figures the pages quote, and fails when a page drifts from the tree.

The rule the generator exists for is the one this suite pins: a page that states a count is generated rather than typed.
So the cases are the classification it publishes (a named schema, an inline one, an answer that is not JSON, and no
answer at all), the export-reader rule it enforces, and both sides of `--check` on a tree small enough to read: the page
it wrote agrees, and a hand edit to that page fails.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("generate_tree_facts", ROOT / "scripts" / "generate_tree_facts.py")
assert spec and spec.loader
facts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(facts)

CONTRACT = {
    "openapi": "3.1.0",
    "paths": {
        "/v1/thing": {
            "get": {"responses": {"200": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Thing"}}}}}},
            "post": {"responses": {"201": {"content": {"application/json": {"schema": {"type": "object"}}}}}},
        },
        "/v1/thing.pdf": {"get": {"responses": {"200": {"content": {"application/pdf": {"schema": {"type": "string"}}}}}}},
        "/v1/logout": {"post": {"responses": {"204": {"description": "no content"}}}},
    },
}


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """A tree with a four-operation contract, one capability, one advisory export and one test module."""
    contract = tmp_path / "contracts" / "openapi"
    contract.mkdir(parents=True)
    (contract / "tracex.openapi.json").write_text(json.dumps(CONTRACT))
    check = tmp_path / "catalog" / "checks" / "CAP-WK-002-npm-lockfile"
    check.mkdir(parents=True)
    (check / "check.json").write_text(json.dumps({
        "id": "CAP-WK-002-npm-lockfile", "weakness_id": "WK-002", "tool_id": "osv-scanner",
        "support_state": "implemented", "languages": ["javascript"],
    }))
    snapshot = tmp_path / "catalog" / "advisories" / "osv-snapshot"
    snapshot.mkdir(parents=True)
    (snapshot / "SNAPSHOT.json").write_text(json.dumps({
        "ecosystem": "npm", "package_count": 3, "record_count": 4,
        "export_last_modified": "Mon, 07 Dec 2026 01:33:44 GMT",
    }))
    tests = tmp_path / "backend" / "tests"
    tests.mkdir(parents=True)
    (tests / "test_one.py").write_text("from tests.helpers import thing\n\ndef test_a():\n    assert thing\n")
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "tree-facts.md").write_text(
        "# Tree facts\n\n<!-- generated: tree-facts -->\n<!-- /generated: tree-facts -->\n")
    return tmp_path


def test_the_four_answers_are_counted_apart(tree: Path) -> None:
    section = facts.render(tree)
    assert "- 4 operations" in section
    assert "1 name a response schema with `$ref`; 1 declare one inline; 2 answer with no JSON schema at all." in section
    assert "| `GET` | `/v1/thing.pdf` | 200 | no JSON schema | application/pdf |" in section


def test_the_section_is_the_same_every_time(tree: Path) -> None:
    assert facts.render(tree) == facts.render(tree)


def test_write_then_check_agrees(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert facts.main(["--root", str(tree)]) == 0
    assert facts.main(["--root", str(tree), "--check"]) == 0
    capsys.readouterr()


def test_a_hand_edit_to_the_page_fails_the_check(tree: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert facts.main(["--root", str(tree)]) == 0
    page = tree / "docs" / "tree-facts.md"
    page.write_text(page.read_text().replace("- 4 operations", "- 5 operations"))
    assert facts.main(["--root", str(tree), "--check"]) == 1
    assert "does not agree with the tree" in capsys.readouterr().out


def test_an_export_with_no_reader_fails(tree: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(facts, "EXPORT_READERS", {})
    assert facts.main(["--root", str(tree)]) == 2
    assert "no capability is paired with it" in capsys.readouterr().out


def test_this_tree_agrees_with_its_page(capsys: pytest.CaptureFixture[str]) -> None:
    assert facts.main(["--root", str(ROOT), "--check"]) == 0
    capsys.readouterr()
