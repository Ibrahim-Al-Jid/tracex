"""R1.2 registry checks: pack manifests, catalogue consistency, capability digests, applicability and exclusions."""
from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path

import pytest

from tracex.core.limits import repo_root
from tracex.core.snapshot import SnapshotFile
from tracex.deterministic.catalog import capability_digest, file_sha256, load_registry
from tracex.deterministic.plan import plan_scan


@pytest.fixture()
def repo_copy(tmp_path: Path) -> Path:
    """The catalogue, plus the code the shipped tool records name.

    A tool record names the module it starts from and its binds follow from that module's imports, so a copy holding
    only catalog/ cannot load the shipped records at all: the module the record names is not there, and the registry
    says so. The copy carries the checks folder and the scan records for the same reason the real tree does.
    """
    shutil.copytree(repo_root() / "catalog", tmp_path / "catalog")
    shutil.copytree(repo_root() / "sandbox" / "checks", tmp_path / "sandbox" / "checks")
    # A proved capability names the scan record behind it and the loader refuses the registry when that record is
    # absent, so the copy carries the records directory too. Without it this fixture tested a tree the runtime would
    # never accept, which is the same gap the worker image had.
    shutil.copytree(repo_root() / "docs" / "records" / "live-runs", tmp_path / "docs" / "records" / "live-runs")
    return tmp_path


def _record(root: Path, check_id: str) -> Path:
    """Where the tree keeps this check: its own folder in the engine."""
    return root / "catalog" / "checks" / check_id / "check.json"


def _edit(path: Path, fn) -> None:  # type: ignore[no-untyped-def]
    doc = json.loads(path.read_text())
    fn(doc)
    path.write_text(json.dumps(doc))


def test_shipped_registry_is_valid_and_covers_every_rule() -> None:
    reg = load_registry()
    assert reg.errors == []
    assert {"WK-001", "WK-014", "WK-015", "WK-016"} <= set(reg.weaknesses)
    # Every rule is held by the check folder that owns it, except a rule built into a reviewed tool, which the tool
    # definition declares and no folder carries.
    in_folders = {rid for rid, r in reg.rules.items() if r.get("check")}
    builtin = {rid for rid, r in reg.rules.items() if r.get("builtin")}
    assert set(reg.rules) == in_folders | builtin and not (in_folders & builtin)
    for cap in reg.capabilities.values():  # every check ships a positive and a clean fixture that exist and are not empty
        for kind in ("positive", "clean"):
            assert any(p.is_file() for p in (repo_root() / cap["fixtures"][kind]).rglob("*")), (cap["id"], kind)


def test_a_language_list_that_names_nothing_is_rejected(repo_copy: Path) -> None:
    # "any" means every file, so a list that names nothing - or names nothing readable - must not reach the resolver:
    # a capability that matches no file is a check that never runs, recorded as inapplicable on every project.
    _edit(_record(repo_copy, "CAP-WK-025-generic-api-key"), lambda d: d.update(languages=[]))
    errs = " | ".join(load_registry(repo_copy).errors)
    assert "languages must be a non-empty list of names" in errs, errs


def test_the_any_sentinel_may_not_be_mixed_with_language_names(repo_copy: Path) -> None:
    # ["any", "python"] reads as two answers and is one: the token already covers every file. Refusing it keeps the
    # record saying what it means, which is the whole point of the token being declared rather than matched loosely.
    _edit(_record(repo_copy, "CAP-WK-025-generic-api-key"), lambda d: d.update(languages=["any", "python"]))
    errs = " | ".join(load_registry(repo_copy).errors)
    assert "languages names any beside ['python']" in errs, errs


def test_rule_change_without_manifest_update_is_rejected(repo_copy: Path) -> None:
    rule = _record(repo_copy, "CAP-WK-014-express-session-httponly").parent / "rules" / "wk-014-session-cookie-httponly.yml"
    rule.write_text(rule.read_text().replace("WARNING", "ERROR"))
    assert any("digest mismatch" in e for e in load_registry(repo_copy).errors)


def test_unlisted_or_missing_rule_file_is_rejected(repo_copy: Path) -> None:
    folder = _record(repo_copy, "CAP-WK-014-express-session-httponly").parent / "rules"
    shutil.copy(folder / "wk-014-session-cookie-httponly.yml", folder / "extra.yml")
    assert any("extra.yml is not listed in check.json" in e for e in load_registry(repo_copy).errors)
    (folder / "extra.yml").unlink()
    (_record(repo_copy, "CAP-WK-016-cors-any-origin-credentials").parent / "rules"
     / "wk-016-cors-reflect-with-credentials.yml").unlink()
    errs = load_registry(repo_copy).errors
    assert any("lists missing rule file" in e for e in errs) and any("dangling rule reference" in e for e in errs)


def test_dangling_references_in_each_direction(repo_copy: Path) -> None:
    _edit(_record(repo_copy, "CAP-WK-014-express-session-httponly"), lambda d: d.update(tool_id="nope"))
    _edit(repo_copy / "catalog/weaknesses/WK-016.json", lambda d: d.update(capability_refs=["CAP-missing"]))
    _edit(repo_copy / "catalog/weaknesses/WK-015.json", lambda d: d.update(rule_refs=[]))
    errs = " | ".join(load_registry(repo_copy).errors)
    assert "dangling tool reference nope" in errs
    assert "dangling capability reference CAP-missing" in errs
    assert "WK-015 does not list it in rule_refs" in errs


def test_a_disagreeing_capability_is_reported_against_its_own_record(repo_copy: Path) -> None:
    # The error used to name the rule left over from an earlier loop, which sent a reader to an unrelated file. It is
    # reported under the record's own id now, and it names the rule that record declares.
    _edit(_record(repo_copy, "CAP-WK-016-koa-cors"), lambda d: d.update(weakness_id="WK-001"))
    errs = load_registry(repo_copy).errors
    assert ("CAP-WK-016-koa-cors: rule maps to WK-016, capability to WK-001") in errs


def test_capability_pinned_to_another_tool_version_is_rejected(repo_copy: Path) -> None:
    _edit(_record(repo_copy, "CAP-WK-001-express-session"), lambda d: d.update(tool_version="0.0.1"))
    assert any("pinned tool_version 0.0.1" in e for e in load_registry(repo_copy).errors)


def test_capability_without_a_clean_fixture_or_with_bad_state_is_rejected(repo_copy: Path) -> None:
    def drop(d):  # type: ignore[no-untyped-def]
        d["fixtures"].pop("clean")
        d["support_state"] = "certified"
    _edit(_record(repo_copy, "CAP-WK-015-errorhandler-unconditional"), drop)
    errs = " | ".join(load_registry(repo_copy).errors)
    assert "no clean fixture declared" in errs and "unknown support_state certified" in errs


def test_duplicate_ids_are_rejected(repo_copy: Path) -> None:
    shutil.copy(repo_copy / "catalog/weaknesses/WK-014.json", repo_copy / "catalog/weaknesses/WK-014-copy.json")
    assert any("duplicate id WK-014" in e for e in load_registry(repo_copy).errors)


def test_a_tool_that_does_not_say_what_evidence_it_gives_is_rejected(repo_copy: Path) -> None:
    """A tool record names the kind of evidence its scanner gives, and the registry refuses one that does not.

    A tool that counts files answers the reviewed-count question; a tool that reports findings answers with its own
    finding on the vulnerable tree and silence elsewhere. The promotion gate asks one or the other, so a record that
    does not say which it is cannot be asked the right question at all.
    """
    tool = repo_copy / "catalog" / "tools" / "semgrep.json"
    _edit(tool, lambda d: d.pop("evidence"))
    assert any("evidence None is not one of" in e for e in load_registry(repo_copy).errors)
    _edit(tool, lambda d: d.update(evidence="noise"))
    assert any("evidence 'noise' is not one of" in e for e in load_registry(repo_copy).errors)


def _rules_manifest():
    """The manifest generator, loaded by path: it lives in scripts/, which is not an importable package."""
    spec = importlib.util.spec_from_file_location("rules_manifest", repo_root() / "scripts" / "rules_manifest.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_generated_rules_map_labels_the_digests_it_writes(tmp_path: Path) -> None:
    """A check folder is scanned like the rest of the tree, so the digests its record carries are labelled.

    The label says what the value is, so a secret scanner reads it as a digest and not as a key it should report.
    """
    folder = tmp_path / "CAP-WK-000-example"
    (folder / "rules").mkdir(parents=True)
    (folder / "rules" / "gitleaks.toml").write_text("title = 'gitleaks'\n")
    (folder / "rules" / "rules.yml").write_text("rules:\n  - id: R1\n")
    files, undigestible = _rules_manifest().check_folder_digests(folder)
    assert set(files) == {"gitleaks.toml", "rules.yml"}
    assert all(value.startswith("sha256:") for value in files.values())
    assert undigestible == []


def test_a_bare_hex_record_and_a_labelled_one_validate_side_by_side(repo_copy: Path) -> None:
    """The label says what the value is; it does not make an older record invalid.

    A tree can hold both while records are rewritten one at a time, and nothing forces a rewrite: the loader compares
    the hash and ignores the label.
    """
    bare = "CAP-WK-014-express-session-httponly"
    labelled = "CAP-WK-001-express-session"
    _edit(_record(repo_copy, bare), lambda d: d["rules"].update(
        {name: digest.split(":", 1)[-1] for name, digest in d["rules"].items()}))
    assert load_registry(repo_copy).errors == []
    records = {cid: json.loads(_record(repo_copy, cid).read_text()) for cid in (bare, labelled)}
    assert not next(iter(records[bare]["rules"].values())).startswith("sha256:")
    assert next(iter(records[labelled]["rules"].values())).startswith("sha256:")


def test_a_toml_config_changes_the_digest_a_cache_keys_on(repo_copy: Path) -> None:
    """A tool whose behaviour a config file changes keeps that file beside its rules, and the digest covers it.

    gitleaks reads TOML, so a check folder that globbed only *.yml would let a config edit reuse results computed
    under the old config.
    """
    cap = "CAP-WK-001-express-session"
    folder = _record(repo_copy, cap).parent / "rules"
    before = capability_digest(load_registry(repo_copy), cap, repo_copy)
    (folder / "gitleaks.toml").write_text("[allowlist]\ndescription = 'x'\n", encoding="utf-8")
    _edit(_record(repo_copy, cap), lambda d: d["rules"].update({"gitleaks.toml": "sha256:" + file_sha256(folder / "gitleaks.toml")}))
    # A new rule file needs its licence row as well, or the registry refuses the tree before the digest is read.
    register = repo_copy / "catalog" / "licence.json"
    document = json.loads(register.read_text(encoding="utf-8"))
    document["rules"].append({"rule_file": f"catalog/checks/{cap}/rules/gitleaks.toml", "source": ".",
                              "source_url": "this repository", "licence": "LicenseRef-TraceX",
                              "family": "first_party", "modified": False, "ships": True, "notice": None,
                              "reviewed_by": "test", "reviewed_at": "2026-12-10"})
    register.write_text(json.dumps(document, indent=2), encoding="utf-8")
    assert load_registry(repo_copy).errors == []
    after = capability_digest(load_registry(repo_copy), cap, repo_copy)
    assert after != before
    (folder / "gitleaks.toml").write_text("[allowlist]\ndescription = 'y'\n", encoding="utf-8")
    errs = load_registry(repo_copy).errors
    assert any("gitleaks.toml changed since check.json was written" in e for e in errs)


def test_capability_digest_binds_tool_version_rules_and_weakness_definition(repo_copy: Path) -> None:
    cap = "CAP-WK-014-express-session-httponly"
    other = "CAP-WK-016-cors-any-origin-credentials"

    def digest(check: str = cap) -> str:
        return capability_digest(load_registry(repo_copy), check, repo_copy)

    d0, other0 = digest(), digest(other)
    assert d0 == digest()  # deterministic
    assert d0 != other0
    # a new tool version changes the digest of every capability that runs on it
    _edit(repo_copy / "catalog/tools/semgrep.json", lambda d: d.update(version="9.9.9"))
    assert digest() != d0
    # a rule edit changes the digest of the check that owns the rule, and of no other check. The record has to follow
    # the file: a record whose digest no longer matches its rule is an invalid registry, and the digest says nothing
    # about a registry that cannot load.
    before, other_before = digest(), digest(other)
    rule = _record(repo_copy, cap).parent / "rules" / "wk-014-session-cookie-httponly.yml"
    rule.write_text(rule.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    assert any("digest mismatch" in e for e in load_registry(repo_copy).errors)
    _edit(_record(repo_copy, cap), lambda d: d["rules"].update({rule.name: "sha256:" + file_sha256(rule)}))
    assert digest() != before
    assert digest(other) == other_before
    # so does a changed weakness definition
    before = digest()
    _edit(repo_copy / "catalog/weaknesses/WK-014.json", lambda d: d.update(source_version="r1.2-2"))
    assert digest() != before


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
        # `cors` is declared and never imported: the declaration alone is what a dependency check is applicable on, and
        # a fixture that imported it too could not tell the two apart (TX-041).
        "src/app.js": "const e = require('express');\n",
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
