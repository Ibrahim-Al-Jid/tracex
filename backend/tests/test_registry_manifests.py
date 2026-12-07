"""R1.2 registry checks: pack manifests, catalogue consistency, capability digests, applicability and exclusions."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tracex.core.limits import repo_root
from tracex.intelligence.tools.applicability import plan_scan
from tracex.intelligence.tools.registry import capability_digest, load_registry, pack_digest
from tracex.modules.ingestion.snapshot import SnapshotFile


@pytest.fixture()
def repo_copy(tmp_path: Path) -> Path:
    for d in ("knowledge", "capabilities", "tool-definitions", "rules"):
        shutil.copytree(repo_root() / d, tmp_path / d)
    return tmp_path


def _edit(path: Path, fn) -> None:  # type: ignore[no-untyped-def]
    doc = json.loads(path.read_text())
    fn(doc)
    path.write_text(json.dumps(doc))


def test_shipped_registry_is_valid_and_covers_every_rule() -> None:
    reg = load_registry()
    assert reg.errors == []
    assert {"WK-001", "WK-014", "WK-015", "WK-016"} <= set(reg.weaknesses)
    # the semgrep pack, plus the rules built into the other two tools: every rule is listed by the pack it runs from
    assert set(reg.packs["configuration"]["rules"]) <= set(reg.rules)
    for pack in ("configuration", "dependency", "internal-checks"):
        assert set(reg.packs[pack]["rules"]) == {rid for rid, r in reg.rules.items() if r["pack"] == pack}
    for cap in reg.capabilities.values():  # every check ships a positive and a clean fixture that exist and are not empty
        for kind in ("positive", "clean"):
            assert any(p.is_file() for p in (repo_root() / cap["fixtures"][kind]).rglob("*")), (cap["id"], kind)


def test_rule_change_without_manifest_update_is_rejected(repo_copy: Path) -> None:
    rule = repo_copy / "rules/configuration/wk-014-session-cookie-httponly.yml"
    rule.write_text(rule.read_text().replace("WARNING", "ERROR"))
    assert any("digest mismatch" in e for e in load_registry(repo_copy).errors)


def test_unlisted_or_missing_rule_file_is_rejected(repo_copy: Path) -> None:
    shutil.copy(repo_copy / "rules/configuration/wk-014-session-cookie-httponly.yml", repo_copy / "rules/configuration/extra.yml")
    assert any("extra.yml is not listed" in e for e in load_registry(repo_copy).errors)
    (repo_copy / "rules/configuration/extra.yml").unlink()
    (repo_copy / "rules/configuration/wk-016-cors-reflect-with-credentials.yml").unlink()
    errs = load_registry(repo_copy).errors
    assert any("lists missing file" in e for e in errs) and any("dangling rule reference" in e for e in errs)


def test_pack_without_manifest_is_rejected(repo_copy: Path) -> None:
    (repo_copy / "rules/configuration/manifest.json").unlink()
    assert any("manifest.json is missing" in e for e in load_registry(repo_copy).errors)


def test_dangling_references_in_each_direction(repo_copy: Path) -> None:
    _edit(repo_copy / "capabilities/CAP-WK-014-express-session-httponly.json", lambda d: d.update(tool_id="nope"))
    _edit(repo_copy / "knowledge/weaknesses/WK-016.json", lambda d: d.update(capability_refs=["CAP-missing"]))
    _edit(repo_copy / "knowledge/weaknesses/WK-015.json", lambda d: d.update(rule_refs=[]))
    errs = " | ".join(load_registry(repo_copy).errors)
    assert "dangling tool reference nope" in errs
    assert "dangling capability reference CAP-missing" in errs
    assert "WK-015 does not list it in rule_refs" in errs


def test_a_disagreeing_capability_is_reported_against_its_own_rule(repo_copy: Path) -> None:
    # Two errors used to name the rule left over from an earlier loop, which sent a reader to an unrelated file.
    _edit(repo_copy / "capabilities/CAP-WK-014-express-session-httponly.json", lambda d: d.update(rule_pack="dependency"))
    _edit(repo_copy / "capabilities/CAP-WK-016-koa-cors.json", lambda d: d.update(weakness_id="WK-001"))
    errs = load_registry(repo_copy).errors
    assert ("CAP-WK-014-express-session-httponly: rule_pack dependency but rule lives in configuration") in errs
    assert ("CAP-WK-016-koa-cors: rule maps to WK-016, capability to WK-001") in errs


def test_capability_pinned_to_another_tool_version_is_rejected(repo_copy: Path) -> None:
    _edit(repo_copy / "capabilities/CAP-WK-001-express-session.json", lambda d: d.update(tool_version="0.0.1"))
    assert any("pinned tool_version 0.0.1" in e for e in load_registry(repo_copy).errors)


def test_capability_without_a_clean_fixture_or_with_bad_state_is_rejected(repo_copy: Path) -> None:
    def drop(d):  # type: ignore[no-untyped-def]
        d["fixtures"].pop("clean")
        d["support_state"] = "certified"
    _edit(repo_copy / "capabilities/CAP-WK-015-errorhandler-unconditional.json", drop)
    errs = " | ".join(load_registry(repo_copy).errors)
    assert "no clean fixture declared" in errs and "unknown support_state certified" in errs


def test_duplicate_ids_are_rejected(repo_copy: Path) -> None:
    shutil.copy(repo_copy / "knowledge/weaknesses/WK-014.json", repo_copy / "knowledge/weaknesses/WK-014-copy.json")
    assert any("duplicate id WK-014" in e for e in load_registry(repo_copy).errors)


def test_capability_digest_binds_tool_version_rules_and_weakness_definition(repo_copy: Path) -> None:
    cap = "CAP-WK-014-express-session-httponly"
    base = load_registry(repo_copy)
    d0 = capability_digest(base, cap)
    assert d0 == capability_digest(load_registry(repo_copy), cap)  # deterministic
    assert d0 != capability_digest(base, "CAP-WK-016-cors-any-origin-credentials")
    # a new tool version changes the digest of every capability that runs on it
    _edit(repo_copy / "tool-definitions/semgrep.json", lambda d: d.update(version="9.9.9"))
    bumped = load_registry(repo_copy)
    assert capability_digest(bumped, cap) != d0 and pack_digest(bumped, "configuration") != pack_digest(base, "configuration")
    # so does a changed weakness definition
    _edit(repo_copy / "knowledge/weaknesses/WK-014.json", lambda d: d.update(source_version="r1.2-2"))
    assert capability_digest(load_registry(repo_copy), cap) != capability_digest(bumped, cap)


def _files(*paths: str) -> list[SnapshotFile]:
    lang = {".js": "javascript", ".ts": "typescript", ".json": "json", ".py": None}
    return [SnapshotFile(p, "0" * 64, 1, lang.get(Path(p).suffix)) for p in paths]


def _tree(root: Path, files: dict[str, str]) -> list[SnapshotFile]:
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    return _files(*files)


def test_inapplicable_checks_and_excluded_files_carry_reasons(tmp_path: Path) -> None:
    files = _tree(tmp_path, {
        "package.json": json.dumps({"dependencies": {"express": "4.19.2", "cors": "2.8.5"}}),
        "src/app.js": "const e = require('express');\nconst cors = require('cors');\n",
        "node_modules/express-session/index.js": "module.exports = 1;\n",
        "public/app.min.js": "var a=1;",
        "tools/build.py": "print(1)\n",
    })
    plan = plan_scan(load_registry(), files, tmp_path)
    assert plan.targets == ["src/app.js"]  # dependency code, minified bundles and other languages are never targets
    assert plan.exclusions == [{"path": "node_modules/express-session/index.js", "reason": "dependency_directory"},
                               {"path": "public/app.min.js", "reason": "minified_bundle"}]
    caps = plan.capabilities
    assert caps["CAP-WK-016-cors-any-origin-credentials"].state == "applicable"  # declared in package.json
    assert caps["CAP-WK-015-errorhandler-unconditional"].state == "not_applicable"
    assert "errorhandler is neither declared" in str(caps["CAP-WK-015-errorhandler-unconditional"].reason)
    # express-session only exists inside node_modules, which is excluded, so it does not count as used
    assert caps["CAP-WK-001-express-session"].state == "not_applicable"


def test_import_alone_makes_a_check_applicable_and_other_languages_do_not(tmp_path: Path) -> None:
    files = _tree(tmp_path, {"a.ts": "import session from 'express-session';\n", "b.js": "const x = 1;\n"})
    plan = plan_scan(load_registry(), files, tmp_path)
    assert plan.capabilities["CAP-WK-014-express-session-httponly"].state == "applicable"
    assert plan.capabilities["CAP-WK-016-cors-any-origin-credentials"].state == "not_applicable"
    (tmp_path / "py").mkdir()
    only_py = plan_scan(load_registry(), _tree(tmp_path / "py", {"m.py": "x = 1\n"}), tmp_path / "py")
    assert only_py.targets == []
    # the source checks say why they have nothing to read; the two dependency checks name what they would need instead
    assert only_py.capabilities["CAP-WK-001-express-session"].reason == "no files in a supported language"
    assert only_py.capabilities["CAP-WK-003-npm-lifecycle-script"].reason == "no package.json in the snapshot"
    assert only_py.capabilities["CAP-WK-002-npm-lockfile"].state == "skipped"
