"""A check folder's rules directory is read as one set: the YAML rules and any config file beside them.

gitleaks changes what it reports with a TOML config, so a config file in a check folder is part of that check's
behaviour. The loader and the record's digests read the same set through one helper, so a file cannot be loaded and left
out of the digest, or digested and never loaded. Rana found the gap this closes: folder-mode loading globbed ``*.yml``
only, so a ``.toml`` beside a rule was invisible to both the loader and the guard.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

from tests.rule_integrity_tree import write_register

from tracex.deterministic.catalog import load_registry

RULE = """rules:
  - id: tracex.wk-001.test-rule
    languages: [javascript]
    severity: WARNING
    message: "A test rule."
    metadata:
      weakness_id: WK-001
      cwe: ["CWE-614"]
      rule_pack: configuration
      rule_version: "1"
    pattern: |
      session({..., cookie: {..., secure: false, ...}, ...})
"""

TOML = """title = "gitleaks config"
[allowlist]
paths = []
"""


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tree(root: Path) -> Path:
    """One check folder holding a YAML rule and a TOML config, and the records it needs to validate."""
    (root / "catalog" / "weaknesses").mkdir(parents=True)
    (root / "catalog" / "tools").mkdir(parents=True)
    # The registry refuses a language token the vocabulary does not name, so the tree carries the vocabulary its record
    # is written against (detection catalogue, step 0.7).
    (root / "catalog" / "families.json").write_text(json.dumps({"version": 1, "families": {"rule": {}},
        "weaknesses": {"WK-001": "rule"}}), encoding="utf-8")
    (root / "catalog" / "languages.json").write_text(json.dumps({"version": 2, "languages": {
        "javascript": {"extensions": [".js"], "model_visible": True, "analysed": True},
        "any": {"sentinel": True, "model_visible": False, "analysed": False}}}), encoding="utf-8")
    # A weakness naming a CWE the taxonomy does not hold is an error, so the tree carries the file it points into.
    (root / "catalog" / "taxonomies").mkdir(parents=True)
    (root / "catalog" / "taxonomies" / "cwe.json").write_text(json.dumps({
        "taxonomy": "CWE", "source": "https://example.invalid/cwe", "retrieved": "test",
        "entries": [{"id": "CWE-614", "name": "Test weakness", "status": "Draft", "abstraction": "Variant"}]}),
        encoding="utf-8")
    (root / "catalog" / "taxonomies" / "cwe-top25-2025.json").write_text(json.dumps({
        "taxonomy": "CWE Top 25", "version": "2025", "source": "https://example.invalid/top25", "retrieved": "test",
        "entries": [{"rank": 1, "id": "CWE-614", "cwes_in_kev": 0}]}), encoding="utf-8")
    (root / "catalog" / "weaknesses" / "WK-001.json").write_text(json.dumps({
        "id": "WK-001", "source_version": "test-1", "capability_refs": ["CAP-WK-001-test"],
        "rule_refs": ["tracex.wk-001.test-rule"], "cwe": ["CWE-614"], "category": "configuration", "family": "rule"}),
        encoding="utf-8")
    (root / "catalog" / "tools" / "semgrep.json").write_text(json.dumps({
        "id": "semgrep", "version": "1.187.0", "profile": "static-offline", "evidence": "files",
        "argv": ["semgrep", "scan"]}),
        encoding="utf-8")

    folder = root / "catalog" / "checks" / "CAP-WK-001-test"
    (folder / "rules").mkdir(parents=True)
    (folder / "rules" / "test-rule.yml").write_text(RULE, encoding="utf-8")
    (folder / "rules" / "gitleaks.toml").write_text(TOML, encoding="utf-8")
    for kind in ("positive", "clean"):
        (folder / "fixtures" / kind).mkdir(parents=True)
        (folder / "fixtures" / kind / "app.js").write_text("const app = 1;\n", encoding="utf-8")
    (folder / "check.json").write_text(json.dumps({
        "id": "CAP-WK-001-test", "version": "1", "weakness_id": "WK-001", "languages": ["javascript"],
        "tool_id": "semgrep", "tool_version": "1.187.0", "rule_id": "tracex.wk-001.test-rule",
        "applicability": {"kind": "rule", "languages": ["javascript"], "frameworks": []},
        "support_state": "implemented", "evidence_requirements": ["file_and_line_locator"],
        "rules": {"test-rule.yml": _digest(folder / "rules" / "test-rule.yml"),
                  "gitleaks.toml": _digest(folder / "rules" / "gitleaks.toml")},
        "fixtures": {"positive": "fixtures/positive", "clean": "fixtures/clean"}}, indent=2), encoding="utf-8")
    write_register(root)
    return folder


def test_a_check_folder_loads_its_yaml_rule_and_digests_its_toml(tmp_path: Path) -> None:
    folder = _tree(tmp_path)
    reg = load_registry(tmp_path)
    assert reg.errors == []
    # The YAML rule is what the loader reads as a rule; the TOML config is digested, not parsed for rules.
    assert "tracex.wk-001.test-rule" in reg.rules
    assert list(reg.rules) == ["tracex.wk-001.test-rule"]
    record = json.loads((folder / "check.json").read_text(encoding="utf-8"))
    assert set(record["rules"]) == {"test-rule.yml", "gitleaks.toml"}
    assert record["rules"]["gitleaks.toml"] == _digest(folder / "rules" / "gitleaks.toml")


def test_the_guard_refuses_a_config_file_the_record_does_not_list(tmp_path: Path) -> None:
    folder = _tree(tmp_path)
    (folder / "rules" / "extra.toml").write_text(TOML, encoding="utf-8")
    reg = load_registry(tmp_path)
    assert any("extra.toml is not listed in check.json" in e for e in reg.errors), reg.errors


def test_the_guard_refuses_a_config_file_whose_digest_does_not_match(tmp_path: Path) -> None:
    folder = _tree(tmp_path)
    (folder / "rules" / "gitleaks.toml").write_text(TOML + "\n# edited after the record was written\n", encoding="utf-8")
    reg = load_registry(tmp_path)
    assert any("gitleaks.toml changed since check.json was written" in e for e in reg.errors), reg.errors


def _promote(folder: Path, kinds: tuple[str, ...], scan: str | None = "docs/records/proof.md") -> None:
    """Make the record claim a proved state, with the trees and the scan record it names."""
    record = json.loads((folder / "check.json").read_text(encoding="utf-8"))
    record["support_state"] = "supported"
    record["fixtures"].update({kind: f"fixtures/{kind}" for kind in kinds})
    for kind in kinds:
        (folder / "fixtures" / kind).mkdir(parents=True, exist_ok=True)
        (folder / "fixtures" / kind / "app.js").write_text("const app = 1;\n", encoding="utf-8")
    if scan is not None:
        record["proof_scan"] = scan
        (folder.parents[2] / scan).parent.mkdir(parents=True, exist_ok=True)
        (folder.parents[2] / scan).write_text("# proof\n", encoding="utf-8")
    (folder / "check.json").write_text(json.dumps(record, indent=2), encoding="utf-8")


def test_a_record_above_implemented_owes_the_four_trees_at_runtime(tmp_path: Path) -> None:
    """The bar is not a pytest fact: a record that claims a proved finding is refused when the registry loads."""
    folder = _tree(tmp_path)
    _promote(folder, ("fixed",), scan=None)
    reg = load_registry(tmp_path)
    assert any("CAP-WK-001-test: supported without a near_miss fixture" in e for e in reg.errors), reg.errors
    assert any("CAP-WK-001-test: supported without a proof_scan record" in e for e in reg.errors), reg.errors


def test_a_bar_refusal_names_the_kind_that_is_missing(tmp_path: Path) -> None:
    folder = _tree(tmp_path)
    _promote(folder, ("fixed", "near_miss"))
    shutil.rmtree(folder / "fixtures" / "near_miss")
    reg = load_registry(tmp_path)
    assert any("CAP-WK-001-test: supported with a missing or empty near_miss fixture" in e for e in reg.errors), reg.errors


def test_a_proof_scan_that_names_no_file_is_refused(tmp_path: Path) -> None:
    folder = _tree(tmp_path)
    _promote(folder, ("fixed", "near_miss"))
    record = json.loads((folder / "check.json").read_text(encoding="utf-8"))
    record["proof_scan"] = "docs/records/not-written.md"  # named, never written
    (folder / "check.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    reg = load_registry(tmp_path)
    assert any("proof_scan docs/records/not-written.md does not exist" in e for e in reg.errors), reg.errors


def test_a_supported_record_with_its_four_trees_and_its_scan_passes(tmp_path: Path) -> None:
    folder = _tree(tmp_path)
    _promote(folder, ("fixed", "near_miss"))
    reg = load_registry(tmp_path)
    assert reg.errors == [], reg.errors


def test_an_implemented_record_owes_no_bar(tmp_path: Path) -> None:
    """`implemented` owes none of the four: it claims a rule, not a proved finding."""
    reg = load_registry(_tree(tmp_path))
    assert not [e for e in reg.errors if "fixture" in e], reg.errors


def _image_copies(dockerfile: Path) -> set[str]:
    """Every source path a Dockerfile's COPY lines bring into the image."""
    sources: set[str] = set()
    for line in dockerfile.read_text(encoding="utf-8").splitlines():
        if not line.startswith("COPY "):
            continue
        args = [a for a in line.split()[1:] if not a.startswith("--")]
        sources.update(args[:-1])
    return sources


def test_the_worker_image_carries_every_scan_record_the_catalogue_cites() -> None:
    """The worker refuses the registry on every job when a cited scan record is absent.

    The pytest jobs run in a full checkout, where every record is present, so the bar passed there while the docker
    job failed at runtime: the image copied `catalog` but not `docs`, and every `proof_scan` path lives under `docs`.
    A record the image does not carry is a bar that only holds where the repository is.
    """
    root = Path(__file__).resolve().parents[2]
    copied = _image_copies(root / "backend/Dockerfile.worker")
    cited = {cap["proof_scan"] for cap in load_registry(root).capabilities.values() if cap.get("proof_scan")}
    assert cited, "no capability cites a scan record"
    missing = sorted(
        path for path in cited
        if not any(path == source or path.startswith(source.rstrip("/") + "/") for source in copied)
    )
    assert missing == [], f"the worker image does not copy {missing}"
