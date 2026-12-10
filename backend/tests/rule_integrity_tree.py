"""A check folder built for the integrity tests: a rule, a TOML config, two fixtures, and its records.

Shared by the three integrity test modules so each of them tests one rule without repeating the tree.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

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


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tree(root: Path, *, argv: list[str] | None = None, tool_extra: dict | None = None) -> Path:
    """One check folder with a rule, a TOML config and two fixtures, and the records it needs to validate."""
    (root / "catalog" / "weaknesses").mkdir(parents=True)
    (root / "catalog" / "tools").mkdir(parents=True)
    # The registry refuses a language token the vocabulary does not name, so a tree that carries check records carries
    # the vocabulary they are written against (phase 5, step 0.7).
    (root / "catalog" / "languages.json").write_text(json.dumps({"version": 2, "languages": {
        "javascript": {"extensions": [".js"], "model_visible": True, "analysed": True},
        "any": {"sentinel": True, "model_visible": False, "analysed": False}}}), encoding="utf-8")
    # The registry refuses a weakness naming a CWE the taxonomy does not hold, so the tree carries the CWE file the
    # weakness points into (phase 5, step 0.5).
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
        "rule_refs": ["tracex.wk-001.test-rule"], "cwe": ["CWE-614"]}), encoding="utf-8")
    tool = {"id": "semgrep", "version": "1.187.0", "profile": "static-offline", "argv": argv or ["semgrep", "scan"]}
    tool.update(tool_extra or {})
    (root / "catalog" / "tools" / "semgrep.json").write_text(json.dumps(tool), encoding="utf-8")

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
        "rules": {"test-rule.yml": digest(folder / "rules" / "test-rule.yml"),
                  "gitleaks.toml": digest(folder / "rules" / "gitleaks.toml")},
        "fixtures": {"positive": "fixtures/positive", "clean": "fixtures/clean"}}, indent=2), encoding="utf-8")
    return folder
