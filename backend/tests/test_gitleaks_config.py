"""The register of the rules the pinned gitleaks default config carries, and the generator that writes it (1.4).

Three things are held together here: the committed config and register are what the generator writes for the same
binary, byte for byte, against the binary itself in the job that installs it; the register names the pinned binary and
the config by digest and size, with the rule count the file actually carries; and every gitleaks capability names a rule
the register holds or one the pack it ships declares, so a hand-typed rule id cannot reach the catalogue.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from tests.tool_requirements import DEFAULT_TOOL_ROOT, tool_reason

from tracex.core.limits import repo_root
from tracex.deterministic.catalog import load_registry
from tracex.deterministic.gitleaks_config import (
    GitleaksConfigUnavailable,
    config_path,
    provenance,
    read_config,
    read_register,
    register_path,
    rule_count_in,
)

ROOT = repo_root()
TOOL_ROOT = Path(os.environ.get("TRACEX_ANALYZER_TOOL_ROOT", str(DEFAULT_TOOL_ROOT)))
VERSION = "8.30.1"
REGISTER = register_path(VERSION, ROOT)
CONFIG = config_path(VERSION, ROOT)
#: The pinned release, as the register records it: the binary the config was read out of, and the config itself.
PINNED_BINARY_SHA256 = "88f91962aa2f93ac6ab281d553b9e125f5197bbbce38f9f2437f7299c32e5509"
PINNED_BINARY_SIZE = 21958840
PINNED_CONFIG_SHA256 = "e163e53b9e7e8a8511e77271e2b323ed057759542a6d988258afe3a1fa329caf"
PINNED_CONFIG_SIZE = 97731
PINNED_RULE_COUNT = 222
#: The rules the sheet names, and the ones the capabilities cite. They are read from the config, not restated as a
#: pattern: a rule that left the pinned release fails here rather than quietly matching nothing.
SHEET_RULES = ("aws-access-token", "gcp-api-key", "github-pat", "github-fine-grained-pat", "gitlab-pat", "private-key")


def _generator():  # noqa: ANN202
    spec = importlib.util.spec_from_file_location("extract_gitleaks_config", ROOT / "tools" / "extract_gitleaks_config.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_register_records_the_pinned_binary_and_config() -> None:
    register = read_register(VERSION, ROOT)
    assert register.binary_sha256 == PINNED_BINARY_SHA256
    assert register.binary_size == PINNED_BINARY_SIZE
    assert register.config_sha256 == PINNED_CONFIG_SHA256
    assert register.config_size == PINNED_CONFIG_SIZE
    assert register.rule_count == PINNED_RULE_COUNT
    assert provenance(VERSION, ROOT)["rule_count"] == PINNED_RULE_COUNT


def test_the_count_is_the_count_the_config_carries() -> None:
    config = read_config(VERSION, ROOT)
    assert rule_count_in(config) == PINNED_RULE_COUNT
    assert len(read_register(VERSION, ROOT).rules) == PINNED_RULE_COUNT


def test_the_committed_config_hashes_to_the_digest_the_register_cites() -> None:
    data = CONFIG.read_bytes()
    assert hashlib.sha256(data).hexdigest() == PINNED_CONFIG_SHA256
    assert len(data) == PINNED_CONFIG_SIZE
    assert json.loads(REGISTER.read_text(encoding="utf-8"))["header"]["config_sha256"] == PINNED_CONFIG_SHA256


def test_every_rule_the_sheet_names_is_in_the_register() -> None:
    ids = read_register(VERSION, ROOT).ids()
    missing = [rule for rule in SHEET_RULES if rule not in ids]
    assert missing == [], missing
    # The two decisions that came out of reading the file rather than a summary of it: there is no Azure storage
    # account key rule and no connection-URI rule at all.
    assert "azure-ad-client-secret" in ids
    assert not [rule for rule in ids if "azure" in rule and "storage" in rule]
    assert not [rule for rule in ids if "postgres" in rule or "conn" in rule or "dsn" in rule or "uri" in rule]


def test_every_gitleaks_capability_names_a_rule_the_register_or_its_pack_holds() -> None:
    """A name comes from the pinned default config or from the pack the check ships, and from nowhere else.

    The register is read out of the pinned binary, so it holds the rules the tool brings. A rule the catalogue adds is
    declared in the pack every secrets check ships, and that file is the second and only other place a rule id can be
    read from.
    """
    ids = read_register(VERSION, ROOT).ids()
    registry = load_registry(ROOT)
    named = {cap["rule_id"].split(".", 1)[1] for cap in registry.capabilities.values()
             if cap["tool_id"] == "gitleaks" and cap["rule_id"].startswith("gitleaks.")}
    assert named, "no gitleaks capability carries a namespaced rule id"
    own: set[str] = set()
    for cap_id, cap in registry.capabilities.items():
        if cap["tool_id"] != "gitleaks":
            continue
        pack = ROOT / "catalog/checks" / cap_id / "rules" / "gitleaks.toml"
        own |= {str(rule["id"]) for rule in tomllib.loads(pack.read_text(encoding="utf-8")).get("rules", [])}
    assert own, "no gitleaks check declares a rule of its own, so this test would prove nothing about the pack"
    assert sorted(named - ids - own) == []


def test_regenerating_from_the_pinned_binary_gives_both_files_back(tmp_path: Path) -> None:
    """The real regeneration: the pinned binary in, the committed config and register out."""
    binary = TOOL_ROOT / "bin" / "gitleaks"
    if not binary.is_file():
        pytest.skip(tool_reason("gitleaks", root=TOOL_ROOT))
    out = tmp_path / CONFIG.name
    register = tmp_path / REGISTER.name
    finished = subprocess.run([sys.executable, str(ROOT / "tools" / "extract_gitleaks_config.py"),
                               "--binary", str(binary), "--out", str(out), "--register", str(register),
                               "--expect-rules", str(PINNED_RULE_COUNT),
                               "--expect-config-sha256", PINNED_CONFIG_SHA256],
                              capture_output=True, text=True, check=False)
    assert finished.returncode == 0, finished.stderr
    assert out.read_bytes() == CONFIG.read_bytes()
    written = json.loads(register.read_text(encoding="utf-8"))
    committed = json.loads(REGISTER.read_text(encoding="utf-8"))
    assert written["header"]["config_sha256"] == committed["header"]["config_sha256"]
    assert written["rules"] == committed["rules"]


def test_a_binary_with_no_config_is_refused(tmp_path: Path) -> None:
    generator = _generator()
    empty = tmp_path / "empty"
    empty.write_bytes(b"\x00\x01\x02 nothing here")
    with pytest.raises(generator.ExtractionError, match="no embedded gitleaks config"):
        generator.extract(empty)


def test_a_binary_with_more_than_one_config_is_refused(tmp_path: Path) -> None:
    generator = _generator()
    two = tmp_path / "two"
    two.write_bytes(b"\x00" + CONFIG.read_bytes() + b"\x00" + CONFIG.read_bytes() + b"\x00")
    with pytest.raises(generator.ExtractionError, match="more than one embedded config"):
        generator.extract(two)


def test_a_miscounted_rule_set_is_refused(tmp_path: Path) -> None:
    generator = _generator()
    fake = tmp_path / "gitleaks"
    fake.write_bytes(b"\x00" + CONFIG.read_bytes() + b"\x00")
    out, register = tmp_path / "out.toml", tmp_path / "out.json"
    code = generator.main(["--binary", str(fake), "--out", str(out), "--register", str(register),
                           "--expect-rules", str(PINNED_RULE_COUNT - 1)])
    assert code == 1
    assert not out.exists() and not register.exists()


def test_a_rule_id_that_is_not_an_id_is_refused() -> None:
    generator = _generator()
    with pytest.raises(generator.ExtractionError, match="no usable id"):
        generator.read_rules(b'title = "gitleaks config"\n[[rules]]\nid = "Not An Id"\n')


def test_a_repeated_rule_id_is_refused() -> None:
    generator = _generator()
    with pytest.raises(generator.ExtractionError, match="appears twice"):
        generator.read_rules(b'title = "x"\n[[rules]]\nid = "same"\n[[rules]]\nid = "same"\n')


def test_a_register_that_disagrees_with_its_rows_does_not_load(tmp_path: Path) -> None:
    document = json.loads(REGISTER.read_text(encoding="utf-8"))
    document["header"]["rule_count"] = 221
    broken = tmp_path / "catalog" / "advisories" / "gitleaks-config" / REGISTER.name
    broken.parent.mkdir(parents=True, exist_ok=True)
    broken.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(GitleaksConfigUnavailable, match="counts 221 rules and the rows are 222"):
        read_register(VERSION, tmp_path)


def test_a_config_that_does_not_hash_to_the_register_does_not_load(tmp_path: Path) -> None:
    register = tmp_path / "catalog" / "advisories" / "gitleaks-config"
    register.mkdir(parents=True, exist_ok=True)
    (register / REGISTER.name).write_text(REGISTER.read_text(encoding="utf-8"), encoding="utf-8")
    (register / CONFIG.name).write_text("title = \"gitleaks config\"\n", encoding="utf-8")
    with pytest.raises(GitleaksConfigUnavailable, match="does not hash to the digest"):
        read_config(VERSION, tmp_path)


def _allowlist_paths() -> list[str]:
    """The path exceptions the repository's own secret scan carries, read from the config the scan runs with.

    The config carries them as ``[[allowlists]]`` entries, one per purpose, so the helper collects the paths from every
    entry rather than from one. The legacy single ``[allowlist]`` table is read as well, if a config ever has one, so
    this follows the file instead of a form of it; gitleaks refuses the two forms together, which is why the array form
    is the one in use and the one this reads.
    """
    import tomllib

    document = tomllib.loads((ROOT / ".gitleaks.toml").read_text(encoding="utf-8"))
    entries = [*document.get("allowlists", [])]
    legacy = document.get("allowlist")
    if isinstance(legacy, dict):
        entries.append(legacy)
    return [path for entry in entries for path in entry.get("paths", [])]


def test_the_only_path_exception_for_the_generated_config_is_that_one_file() -> None:
    """The config carries rule regexes, so the secret scan reports one of them as a key shape. The exception that covers
    it is the exact file, never a directory: a glob would exempt every future file in that directory, and the file is
    excluded only because it is a generated rule set whose bytes the regeneration test compares."""
    import re

    relative = CONFIG.relative_to(ROOT).as_posix()
    matching = [entry for entry in _allowlist_paths() if re.search(entry, relative)]
    expected = "^" + relative.replace(".", r"\.") + "$"
    assert matching == [expected], matching
    assert matching[0].startswith("^") and matching[0].endswith("$"), matching[0]


def _compares_bytes(node: object, names: set[str]) -> bool:
    """True when this node is a comparison whose two sides both read bytes, one from each of the given names.

    Read structurally rather than by searching the file text: a guard that greps for its own assertion string passes even
    when the assertion it looks for has been replaced, which is how this guard failed the first time.
    """
    import ast

    if not isinstance(node, ast.Compare) or not isinstance(node.ops[0], ast.Eq) or len(node.comparators) != 1:
        return False
    sides = (node.left, node.comparators[0])
    seen: set[str] = set()
    for side in sides:
        if not (isinstance(side, ast.Call) and isinstance(side.func, ast.Attribute)
                and side.func.attr == "read_bytes" and isinstance(side.func.value, ast.Name)):
            return False
        seen.add(side.func.value.id)
    return seen == names


def test_the_regeneration_compares_the_exact_file_the_scan_excludes() -> None:
    """The excluded path and the compared path are the same file, and the comparison is of bytes.

    The regeneration test writes a fresh copy from the pinned binary and compares it to the committed file. This test
    walks that function's own body, so replacing the byte comparison with a size comparison, a hash of one side or
    anything weaker fails here rather than passing because the words are still somewhere in the file.
    """
    import ast
    import re

    relative = CONFIG.relative_to(ROOT).as_posix()
    assert any(re.search(entry, relative) for entry in _allowlist_paths()), relative
    assert CONFIG == ROOT / "catalog" / "advisories" / "gitleaks-config" / "8.30.1.toml"
    tree = ast.parse((ROOT / "backend" / "tests" / "test_gitleaks_config.py").read_text(encoding="utf-8"))
    body = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "test_regenerating_from_the_pinned_binary_gives_both_files_back":
            body = node
            break
    assert body is not None, "the regeneration test is gone"
    comparisons = [n for n in ast.walk(body) if _compares_bytes(n, {"out", "CONFIG"})]
    assert comparisons, "the regeneration test no longer compares the written bytes to the committed bytes"
