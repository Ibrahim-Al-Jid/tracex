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


def licence_row(path: str, **extra: object) -> dict:
    """One licence register row, first-party unless a test says otherwise."""
    row = {"rule_file": path, "source": ".", "source_url": "this repository",
           "licence": "LicenseRef-TraceX", "family": "first_party", "modified": False, "ships": True,
           "notice": None, "reviewed_by": "TraceX-authored: no third-party licence to review",
           "reviewed_at": "2026-12-10"}
    row.update(extra)
    return row


def write_register(root: Path, rows: list[dict] | None = None) -> None:
    """Write a licence register covering every rule file the tree holds, unless a test supplies its own rows."""
    if rows is None:
        rows = [licence_row(path.relative_to(root).as_posix())
                for path in sorted((root / "catalog" / "checks").glob("*/rules/*")) if path.is_file()]
    (root / "catalog" / "licence.json").write_text(json.dumps({"schema": 1, "rules": rows}, indent=2),
                                                   encoding="utf-8")


def tree(root: Path, *, argv: list[str] | None = None, tool_extra: dict | None = None,
         licence_rows: list[dict] | None = None) -> Path:
    """One check folder with a rule, a TOML config and two fixtures, and the records it needs to validate.

    The licence register travels with it: the registry refuses a rule file with no row (detection catalogue, step 1.2), so a tree
    that carries rule files carries the register that names them. ``licence_rows`` replaces the default two rows, which
    is how the refusal tests get a register that is wrong in one way.
    """
    (root / "catalog" / "weaknesses").mkdir(parents=True)
    (root / "catalog" / "tools").mkdir(parents=True)
    # The registry refuses a language token the vocabulary does not name, so a tree that carries check records carries
    # the vocabulary they are written against (detection catalogue, step 0.7).
    # The adjudication family a weakness is judged by, in the file the policy reads it from.
    (root / "catalog" / "families.json").write_text(json.dumps({"version": 1, "families": {"rule": {}},
                                                               "weaknesses": {"WK-001": "rule"}}), encoding="utf-8")
    (root / "catalog" / "languages.json").write_text(json.dumps({"version": 2, "languages": {
        "javascript": {"extensions": [".js"], "model_visible": True, "analysed": True},
        "any": {"sentinel": True, "model_visible": False, "analysed": False}}}), encoding="utf-8")
    # The registry refuses a weakness naming a CWE the taxonomy does not hold, so the tree carries the CWE file the
    # weakness points into (detection catalogue, step 0.5).
    (root / "catalog" / "taxonomies").mkdir(parents=True)
    (root / "catalog" / "taxonomies" / "cwe.json").write_text(json.dumps({
        "taxonomy": "CWE", "source": "https://example.invalid/cwe", "retrieved": "test",
        "entries": [{"id": "CWE-614", "name": "Test weakness", "status": "Draft", "abstraction": "Variant"}]}),
        encoding="utf-8")
    (root / "catalog" / "taxonomies" / "cwe-top25-2025.json").write_text(json.dumps({
        "taxonomy": "CWE Top 25", "version": "2025", "source": "https://example.invalid/top25", "retrieved": "test",
        "entries": [{"rank": 1, "id": "CWE-614", "cwes_in_kev": 0}]}), encoding="utf-8")
    (root / "catalog" / "weaknesses" / "WK-001.json").write_text(json.dumps({
        "id": "WK-001", "category": "configuration", "family": "rule", "source_version": "test-1",
        "capability_refs": ["CAP-WK-001-test"],
        "rule_refs": ["tracex.wk-001.test-rule"], "cwe": ["CWE-614"]}), encoding="utf-8")
    # The tool says what kind of evidence it gives: a `files` tool is asked for the files it read, a `findings` tool for
    # its own finding, and the registry refuses a tool that does not say (detection catalogue, step 2.4).
    tool = {"id": "semgrep", "version": "1.187.0", "profile": "static-offline", "evidence": "files",
            "argv": argv or ["semgrep", "scan"]}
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
    rows = licence_rows if licence_rows is not None else [
        licence_row("catalog/checks/CAP-WK-001-test/rules/test-rule.yml"),
        licence_row("catalog/checks/CAP-WK-001-test/rules/gitleaks.toml")]
    (root / "catalog" / "licence.json").write_text(json.dumps({"schema": 1, "rules": rows}, indent=2),
                                                   encoding="utf-8")
    return folder
