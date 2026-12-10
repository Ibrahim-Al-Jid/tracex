"""A layout-independent view of the registry, so a move can be proven not to change what it carries.

The registry is read from ``catalog/`` or from the older folders it replaces (see ``load_registry``). This module
reduces whichever layout it was read from to the same shape: the weakness records, the tool definitions, the rules and,
for every check, the fields that describe it plus the content of its rule files and its fixtures. Two layouts that carry
the same detection knowledge reduce to the same document, which is what ``test_registry_equality.py`` compares against
the committed baseline.

Paths are deliberately not part of the view: they are what a move changes. Content is: a rule file or a fixture that
changed shows up here even if everything still loads.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from tracex.core.limits import repo_root
from tracex.deterministic.catalog import Registry, load_registry

# The fields that describe a check. Everything else a record may carry (where its rules live, where its fixtures live,
# which folder it used to be grouped by) is a property of the layout, not of the check.
CHECK_FIELDS = ("id", "version", "weakness_id", "languages", "frameworks", "tool_id", "tool_version", "rule_id",
                "applicability", "support_state", "evidence_requirements", "limitations")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tree(path: Path) -> dict[str, str]:
    """Every file under a fixture folder by path relative to it, so the folder can move without changing the view."""
    if not path.is_dir():
        return {}
    return {p.relative_to(path).as_posix(): _sha(p) for p in sorted(path.rglob("*")) if p.is_file()}


def fingerprint(root: Path | None = None) -> dict[str, Any]:
    root = root or repo_root()
    reg: Registry = load_registry(root)
    checks: dict[str, Any] = {}
    for cid, cap in sorted(reg.capabilities.items()):
        rules = {Path(rule["file"]).name: _sha(root / rule["file"])
                 for rid, rule in reg.rules.items() if rid == cap.get("rule_id") and not rule.get("builtin")}
        checks[cid] = {
            **{k: cap.get(k) for k in CHECK_FIELDS},
            "rule_files": rules,
            "fixtures": {kind: _tree(root / rel) for kind, rel in sorted(cap.get("fixtures", {}).items())},
        }
    rules: dict[str, Any] = {}
    for rid, rule in sorted(reg.rules.items()):
        meta = rule["metadata"]
        rules[rid] = {"weakness_id": meta.get("weakness_id"), "cwe": sorted(meta.get("cwe") or []),
                      "rule_version": meta.get("rule_version"), "rule_pack": meta.get("rule_pack"),
                      "builtin": bool(rule.get("builtin"))}
    # The binds are derived from the tool's own imports, so they are a property of the code, not of the record: the code
    # digest already covers them, and naming the entry module adds nothing a reader of the baseline needs.
    tools = {tid: {k: v for k, v in sorted(tool.items()) if k not in ("extra_ro_binds", "derive_ro_binds")}
             for tid, tool in sorted(reg.tools.items())}
    return {"weaknesses": {wid: wk for wid, wk in sorted(reg.weaknesses.items())},
            "tools": tools, "checks": checks, "rules": rules}


def main() -> int:
    """Write the baseline this module's test compares against. Run by hand when the registry is meant to change."""
    target = Path(__file__).with_name("fixtures") / "registry-baseline.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(fingerprint(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
