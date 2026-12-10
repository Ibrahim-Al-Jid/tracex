"""Every file a check's rules directory holds is digested, including a dotfile with no suffix.

A file the digest set does not cover can change what a scanner reports without changing the record or the cache key, so
the scan is replayed from an entry the change never invalidated. ``.trivyignore`` was exactly that: a dotfile, no
suffix, invisible to both the record and the cache.
"""
from __future__ import annotations

import json
from pathlib import Path

from tests.rule_integrity_tree import digest, tree, write_register

from tracex.deterministic.catalog import load_registry


def test_a_dotfile_config_is_digested_like_any_other(tmp_path: Path) -> None:
    folder = tree(tmp_path)
    ignore = folder / "rules" / ".trivyignore"
    ignore.write_text("CVE-2024-0001\n", encoding="utf-8")
    record = json.loads((folder / "check.json").read_text(encoding="utf-8"))
    record["rules"][".trivyignore"] = digest(ignore)
    (folder / "check.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    write_register(tmp_path)  # a new rule file needs its licence row, or the registry refuses the tree
    reg = load_registry(tmp_path)
    assert reg.errors == []


def test_a_file_in_a_rules_directory_that_cannot_be_digested_is_an_error(tmp_path: Path) -> None:
    folder = tree(tmp_path)
    (folder / "rules" / "notes.md").write_text("how this rule works\n", encoding="utf-8")
    reg = load_registry(tmp_path)
    assert any("rules/notes.md is in the rules directory and is not digested" in e for e in reg.errors), reg.errors
