"""No tool definition names a rule pack, and none names a path inside one.

A definition used to name the pack its rules came from, and the sandbox bound `<repo>/rules/<pack>` at `/work/rules`, so
a definition could name `/work/rules/<pack>/file` - one segment wrong inside the sandbox, invisible to every unit test
and failing only when the real binary ran. The packs are gone: the checks own their rules, the pipeline assembles the
directory, and the sandbox binds it at `/work/rules`. This test is the guard that the definitions say exactly that and
never a folder in the repository.

"""
from __future__ import annotations

import json

from tracex.core.limits import repo_root
from tracex.intelligence.tools.registry import load_registry

REPO = repo_root()


def test_no_tool_definition_names_a_rule_pack_or_a_path_inside_one() -> None:
    reg = load_registry(REPO)
    assert not reg.errors
    for tool in reg.tools.values():
        assert "rule_pack" not in tool, f"{tool['id']} still names a rule pack"
        for arg in tool.get("argv", []):
            if not isinstance(arg, str) or not arg.startswith("/work/rules"):
                continue
            # The one thing a definition may name is the mount itself: the pipeline assembles the directory from the
            # checks the run covers and the dispatcher hands it to the sandbox.
            assert arg == "/work/rules", f"{tool['id']} names {arg}, a path inside a pack that does not exist"
    # The secrets config is the one every branch of this work names. It is no longer a path inside a pack: the tool
    # names the file and each check that runs it ships its own copy, so what the sandbox binds is the check's file.
    assert reg.tools["gitleaks"]["config_file"] == "gitleaks.toml"
    covering = [cap for cap in reg.capabilities.values() if cap["tool_id"] == "gitleaks"]
    assert covering, "gitleaks declares a config and no check covers it"
    for cap in covering:
        assert "gitleaks.toml" in cap.get("rules", {}), f"{cap['id']} does not ship the config it runs with"
    # The misconfiguration ignore file took the same route: the tool names the file, the check that runs it ships its
    # copy, and no definition names a path inside a pack any more. The pack path it used to name is gone with the pack.
    assert reg.tools["trivy"]["config_file"] == ".trivyignore"
    misconfiguration = [cap for cap in reg.capabilities.values() if cap["tool_id"] == "trivy"]
    assert misconfiguration, "trivy declares a config and no check covers it"
    for cap in misconfiguration:
        assert ".trivyignore" in cap.get("rules", {}), f"{cap['id']} does not ship the config it runs with"


def test_the_secrets_config_the_sandbox_binds_is_the_checks_and_not_the_repositorys() -> None:
    reg = load_registry(REPO)
    argv = reg.tools["gitleaks"]["argv"]
    # The tool names the file; the covered checks supply it, one copy each, and the dispatcher resolves it.
    assert argv[argv.index("--config") + 1] == "{config}"
    assert reg.tools["gitleaks"]["config_file"] == "gitleaks.toml"
    pack_config = REPO / "engine/checks/CAP-WK-025-aws-access-token/rules/gitleaks.toml"
    assert pack_config.is_file()
    # The repository's own scan keeps its allowlist; the pack's config has none, so the fixtures are scanned like any
    # other file in the sandbox. Two files, two jobs, and this asserts the split rather than trusting it.
    assert "allowlist" in (REPO / ".gitleaks.toml").read_text(encoding="utf-8")
    assert "[allowlist]" not in pack_config.read_text(encoding="utf-8")


def test_a_check_config_is_inside_the_records_digest() -> None:
    """The config the sandbox binds is digested by the record that ships it, in both folders that declare it."""
    for cid in ("CAP-WK-025-aws-access-token", "CAP-WK-025-generic-api-key"):
        record = json.loads((REPO / "engine/checks" / cid / "check.json").read_text(encoding="utf-8"))
        assert "gitleaks.toml" in record["rules"], f"{cid} ships a config outside its digest discipline"
