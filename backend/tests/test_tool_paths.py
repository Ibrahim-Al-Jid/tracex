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
    # The secrets config is the one every branch of this work names; a tree tool's ignore file joins it where that
    # tool exists. Semgrep's rules dir is built from its rule_pack, so it never appears as an argv path.
    assert ("gitleaks", "/work/rules/gitleaks.toml") in checked


def test_the_secrets_config_the_sandbox_binds_is_the_packs_and_not_the_repositorys() -> None:
    reg = load_registry(REPO)
    argv = reg.tools["gitleaks"]["argv"]
    assert argv[argv.index("--config") + 1] == "/work/rules/gitleaks.toml"
    pack_config = REPO / "rules/secrets/gitleaks.toml"
    assert pack_config.is_file()
    # The repository's own scan keeps its allowlist; the pack's config has none, so the fixtures are scanned like any
    # other file in the sandbox. Two files, two jobs, and this asserts the split rather than trusting it.
    assert "allowlist" in (REPO / ".gitleaks.toml").read_text(encoding="utf-8")
    assert "[allowlist]" not in pack_config.read_text(encoding="utf-8")


def test_a_pack_config_is_inside_the_manifest_digest() -> None:
    man = json.loads((REPO / "rules/secrets/manifest.json").read_text(encoding="utf-8"))
    assert "gitleaks.toml" in man["files"], "the config the sandbox binds is outside the pack's digest discipline"
