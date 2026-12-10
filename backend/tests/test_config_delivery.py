"""One tool run, one config: the checks it covers have to agree on the file it hands the tool.

A check folder is its own pack, so a check that reads a config file ships it in its own ``rules/`` directory. A run
covers several checks, so the copies have to be the same file: no declaration is a refusal, and two different files is a
refusal that names both, because picking one would run a check under a config it did not ship.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from tests.rule_integrity_tree import RULE, TOML, digest, tree, write_register

from tracex.deterministic.catalog import load_registry
from tracex.deterministic.dispatch.failure import ToolFailure
from tracex.deterministic.dispatch.runner import resolve_config


def test_an_argv_placeholder_the_runner_does_not_supply_fails_the_registry(tmp_path: Path) -> None:
    tree(tmp_path, argv=["gitleaks", "detect", "--config", "{rules_file}"])
    reg = load_registry(tmp_path)
    assert any("argv placeholder {rules_file} is not one the runner supplies" in e for e in reg.errors), reg.errors


def test_config_in_argv_without_a_config_file_name_fails_the_registry(tmp_path: Path) -> None:
    tree(tmp_path, argv=["gitleaks", "detect", "--config", "{config}"])
    reg = load_registry(tmp_path)
    assert any("argv uses {config} but config_file is not a plain file name" in e for e in reg.errors), reg.errors


def test_a_config_file_that_argv_never_uses_fails_the_registry(tmp_path: Path) -> None:
    tree(tmp_path, tool_extra={"config_file": "gitleaks.toml"})
    reg = load_registry(tmp_path)
    assert any("config_file gitleaks.toml is declared but argv never uses {config}" in e
               for e in reg.errors), reg.errors


def _registry_with_two_checks(root: Path, first: str, second: str) -> object:
    """Two check folders that both declare the same config file name, with the given contents."""
    folder = tree(root)
    record = json.loads((folder / "check.json").read_text(encoding="utf-8"))
    record["rules"] = {"test-rule.yml": record["rules"]["test-rule.yml"], "gitleaks.toml": digest(folder / "rules" / "gitleaks.toml")}
    (folder / "check.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    (folder / "rules" / "gitleaks.toml").write_text(first, encoding="utf-8")
    record["rules"]["gitleaks.toml"] = digest(folder / "rules" / "gitleaks.toml")
    (folder / "check.json").write_text(json.dumps(record, indent=2), encoding="utf-8")

    other = root / "catalog" / "checks" / "CAP-WK-001-test-two"
    (other / "rules").mkdir(parents=True)
    (other / "rules" / "gitleaks.toml").write_text(second, encoding="utf-8")
    (other / "rules" / "test-rule-two.yml").write_text(RULE.replace("test-rule", "test-rule-two"), encoding="utf-8")
    (other / "fixtures" / "positive").mkdir(parents=True)
    (other / "fixtures" / "clean").mkdir(parents=True)
    (other / "fixtures" / "positive" / "app.js").write_text("const app = 1;\n", encoding="utf-8")
    (other / "fixtures" / "clean" / "app.js").write_text("const app = 1;\n", encoding="utf-8")
    (other / "check.json").write_text(json.dumps({
        "id": "CAP-WK-001-test-two", "version": "1", "weakness_id": "WK-001", "languages": ["javascript"],
        "tool_id": "semgrep", "tool_version": "1.187.0", "rule_id": "tracex.wk-001.test-rule-two",
        "applicability": {"kind": "rule", "languages": ["javascript"], "frameworks": []},
        "support_state": "implemented", "evidence_requirements": ["file_and_line_locator"],
        "rules": {"gitleaks.toml": digest(other / "rules" / "gitleaks.toml"),
                  "test-rule-two.yml": digest(other / "rules" / "test-rule-two.yml")},
        "fixtures": {"positive": "fixtures/positive", "clean": "fixtures/clean"}}, indent=2), encoding="utf-8")
    (root / "catalog" / "weaknesses" / "WK-001.json").write_text(json.dumps({
        "id": "WK-001", "source_version": "test-1",
        "capability_refs": ["CAP-WK-001-test", "CAP-WK-001-test-two"],
        "rule_refs": ["tracex.wk-001.test-rule", "tracex.wk-001.test-rule-two"], "cwe": ["CWE-614"]}),
        encoding="utf-8")
    write_register(root)  # both folders' rule and config files, so the licence register covers them
    return load_registry(root)


def test_two_checks_that_ship_the_same_config_resolve_to_the_first(tmp_path: Path) -> None:
    reg = _registry_with_two_checks(tmp_path, TOML, TOML)
    assert reg.errors == []
    tool = reg.tools["semgrep"]
    tool["config_file"] = "gitleaks.toml"
    check, path = resolve_config(reg, tool, ["CAP-WK-001-test", "CAP-WK-001-test-two"])
    assert check == "CAP-WK-001-test"
    assert path == "/work/rules/CAP-WK-001-test/gitleaks.toml"


def test_two_checks_that_ship_different_configs_refuse_and_name_both(tmp_path: Path) -> None:
    reg = _registry_with_two_checks(tmp_path, TOML, TOML + "\n# a second check tuned it\n")
    assert reg.errors == []
    tool = reg.tools["semgrep"]
    tool["config_file"] = "gitleaks.toml"
    with pytest.raises(ToolFailure) as caught:
        resolve_config(reg, tool, ["CAP-WK-001-test", "CAP-WK-001-test-two"])
    assert caught.value.status == "config_conflict"
    assert "CAP-WK-001-test" in caught.value.detail and "CAP-WK-001-test-two" in caught.value.detail
    # The detail names each check and the digest it ships, so a person can see what disagreed without re-deriving it.
    assert caught.value.detail.count("=") == 2
    first_digest = digest(Path(tmp_path) / "catalog" / "checks" / "CAP-WK-001-test" / "rules" / "gitleaks.toml")
    assert first_digest in caught.value.detail


def test_a_run_with_no_covered_check_declaring_the_config_refuses(tmp_path: Path) -> None:
    tree(tmp_path)
    reg = load_registry(tmp_path)
    tool = dict(reg.tools["semgrep"], config_file="not-declared-anywhere.toml")
    with pytest.raises(ToolFailure) as caught:
        resolve_config(reg, tool, ["CAP-WK-001-test"])
    assert caught.value.status == "config_not_declared"
