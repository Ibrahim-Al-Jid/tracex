"""Which config file an invocation hands the tool, and how a run splits by it.

A check folder is its own pack, so a check that reads a config file ships it in its own ``rules/`` directory. A run
covers several checks, so the stage groups them by the copy they ship and invokes the tool once per distinct copy
(``config_groups``): each check runs under the file it shipped, and a check that tunes its pack does not have to agree
with the checks beside it. ``resolve_config`` is the single-invocation view, so it refuses rather than choosing when the
covered checks disagree, and a run whose checks declare no copy at all is still a refusal that names the file.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from tests.rule_integrity_tree import RULE, TOML, digest, tree, write_register

from tracex.deterministic.catalog import load_registry
from tracex.deterministic.dispatch.failure import ToolFailure
from tracex.deterministic.dispatch.runner import ToolResult, config_groups, merge_results, resolve_config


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
        "id": "WK-001", "category": "configuration", "family": "rule", "source_version": "test-1",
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


def test_checks_that_ship_the_same_config_are_one_group(tmp_path: Path) -> None:
    reg = _registry_with_two_checks(tmp_path, TOML, TOML)
    tool = dict(reg.tools["semgrep"], config_file="gitleaks.toml")
    assert config_groups(reg, tool, ["CAP-WK-001-test", "CAP-WK-001-test-two"]) == [
        ["CAP-WK-001-test", "CAP-WK-001-test-two"]]


def test_checks_that_ship_different_configs_are_two_groups(tmp_path: Path) -> None:
    """A check that tunes its own pack runs under it, and the checks that share a pack still run together once."""
    reg = _registry_with_two_checks(tmp_path, TOML, TOML + "\n# a second check tuned it\n")
    tool = dict(reg.tools["semgrep"], config_file="gitleaks.toml")
    assert sorted(config_groups(reg, tool, ["CAP-WK-001-test", "CAP-WK-001-test-two"])) == [
        ["CAP-WK-001-test"], ["CAP-WK-001-test-two"]]
    # The split is by digest and not by input order, so the same covered set always resolves the same invocations.
    again = config_groups(reg, tool, ["CAP-WK-001-test-two", "CAP-WK-001-test"])
    assert again == config_groups(reg, tool, ["CAP-WK-001-test", "CAP-WK-001-test-two"])


def test_a_tool_that_reads_no_config_is_one_group(tmp_path: Path) -> None:
    tree(tmp_path)
    reg = load_registry(tmp_path)
    tool = {key: value for key, value in reg.tools["semgrep"].items() if key != "config_file"}
    assert config_groups(reg, tool, ["CAP-WK-001-test"]) == [["CAP-WK-001-test"]]


def test_the_invocations_merge_into_one_result_per_tool() -> None:
    """Two configs, two invocations: one result that carries both read sets, both findings and both config paths."""
    first = ToolResult("gitleaks", "8.30.1", "ok", 10, 5, 100, observations=[{"rule": "a"}],
                       scanned_paths=["app.py", "b.env"], notes=["note one"],
                       config_path="catalog/checks/A/rules/gitleaks.toml",
                       config_paths={"A": "catalog/checks/A/rules/gitleaks.toml"},
                       checks_seen=frozenset({"KSV-0013"}))
    second = ToolResult("gitleaks", "8.30.1", "ok", 20, 7, 200, observations=[{"rule": "b"}],
                        scanned_paths=["c.env"], config_path="catalog/checks/B/rules/gitleaks.toml",
                        config_paths={"B": "catalog/checks/B/rules/gitleaks.toml"},
                        checks_seen=frozenset({"KSV-0017"}))
    merged = merge_results([first, second])
    assert merged.tool_id == "gitleaks" and merged.status == "ok" and merged.failure_reason is None
    assert merged.observations == [{"rule": "a"}, {"rule": "b"}]
    assert merged.scanned_paths == ["app.py", "b.env", "c.env"]
    assert (merged.elapsed_ms, merged.cpu_ms, merged.output_bytes) == (30, 12, 300)
    assert merged.config_paths == {"A": "catalog/checks/A/rules/gitleaks.toml",
                                  "B": "catalog/checks/B/rules/gitleaks.toml"}
    # No single file stands for the tool's run, so the one-value field stays empty rather than picking one.
    assert merged.config_path is None
    # What the tool reported on is the union: a check named under either invocation was evaluated.
    assert merged.checks_seen == frozenset({"KSV-0013", "KSV-0017"})


def test_an_invocation_that_failed_fails_the_tool() -> None:
    """A run that could not read the tree under one of its configs has not read the tree."""
    ok = ToolResult("gitleaks", "8.30.1", "ok", 10, 5, 100, observations=[{"rule": "a"}],
                    config_paths={"A": "catalog/checks/A/rules/gitleaks.toml"})
    failed = ToolResult("gitleaks", "8.30.1", "failed", 0, 0, 0, failure_reason="gitleaks: the tool did not start")
    merged = merge_results([ok, failed])
    assert merged.status == "failed" and merged.failure_reason == "gitleaks: the tool did not start"
