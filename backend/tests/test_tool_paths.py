"""Every path a tool definition hands the sandbox must exist inside the pack it names.

The sandbox binds `<repo>/rules/<pack>` at `/work/rules`, so a definition that says `/work/rules/<pack>/file` is one
segment wrong: inside the sandbox the file is `/work/rules/file`. That mistake is invisible to every unit test and fails
only when the real binary runs, which is how it survived until a real run. This test is the guard for it.
"""

from __future__ import annotations

import json

from tracex.core.limits import repo_root
from tracex.intelligence.tools.registry import load_registry

REPO = repo_root()


def test_every_rules_path_a_tool_names_exists_inside_its_pack() -> None:
    reg = load_registry(REPO)
    assert not reg.errors
    checked: list[tuple[str, str]] = []
    for tool in reg.tools.values():
        pack = tool.get("rule_pack")
        for arg in tool.get("argv", []):
            if not isinstance(arg, str) or not arg.startswith("/work/rules/"):
                continue
            assert pack, f"{tool['id']} names {arg} but declares no rule pack"
            inside = arg[len("/work/rules/"):]
            target = REPO / "rules" / pack / inside
            assert target.is_file(), f"{tool['id']} names {arg}, which is {target}, and it is not there"
            checked.append((tool["id"], arg))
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
    assert not [c for c in checked if c[0] == "trivy"], checked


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
