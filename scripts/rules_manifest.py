"""Write rules/<pack>/manifest.json: the digest of every rule file and the rule ids in each pack.

    python scripts/rules_manifest.py          # regenerate all manifests
    python scripts/rules_manifest.py --check  # fail when a manifest is out of date

The registry refuses to load a pack whose files do not match its manifest, so a rule change is always a visible,
reviewed manifest change too. The tool a pack runs on and the pack version are kept from the existing manifest.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def build(pack: Path) -> dict:
    old = json.loads((pack / "manifest.json").read_text()) if (pack / "manifest.json").is_file() else {}
    # A tool whose behaviour a config file changes keeps that file beside its rules (gitleaks reads TOML), so the
    # manifest digests it too: a config change has to change the digest the tool cache keys on. Only YAML defines rules.
    digested = sorted(f for f in pack.glob("*") if f.is_file() and f.suffix in (".yml", ".yaml", ".toml"))
    rules_files = [f for f in digested if f.suffix in (".yml", ".yaml")]
    # The label says what the value is, so a secret scanner reads it as a digest and not as a key it should report.
    files = {f.name: "sha256:" + hashlib.sha256(f.read_bytes()).hexdigest() for f in digested}
    rules = [r["id"] for f in rules_files for r in (yaml.safe_load(f.read_text()) or {}).get("rules", [])]
    # A pack can also hold rules built into its tool (no rule file): the tool definition declares them, so they are
    # part of the manifest and change with it.
    tool_id = old.get("tool_id")
    for tool_file in sorted((ROOT / "engine" / "tools").glob("*.json")):
        tool = json.loads(tool_file.read_text())
        if tool.get("rule_pack") == pack.name:
            tool_id = tool["id"]
            rules += list(tool.get("builtin_rules", {}))
    return {"pack": pack.name, "version": old.get("version", "1"), "tool_id": tool_id or "semgrep",
            "files": files, "rules": sorted(rules)}


# The digest set is repeated here on purpose: this script is the integrity artifact and has to say what a rule file is
# without importing the registry it checks. A file in a rules directory that is neither a rule nor a known config name
# cannot be digested, and that is an error rather than a silent omission.
RULE_SUFFIXES = (".yml", ".yaml")
CONFIG_SUFFIXES = (".toml",)
CONFIG_NAMES = (".trivyignore",)


def check_folder_digests(check_dir: Path) -> tuple[dict[str, str], list[str]]:
    """The digest of every file a check folder's rules directory holds, and the ones it cannot digest.

    A moved check keeps its own manifest: the ``rules`` map inside its ``check.json``. The registry refuses a folder
    whose files do not match that map, so the same rule applies to a check folder as to a pack - a rule or config change
    is a visible, reviewed record change too.
    """
    rules_dir = check_dir / "rules"
    files: dict[str, str] = {}
    undigestible: list[str] = []
    if not rules_dir.is_dir():
        return files, undigestible
    for path in sorted(p for p in rules_dir.iterdir() if p.is_file()):
        if path.suffix in RULE_SUFFIXES + CONFIG_SUFFIXES or path.name in CONFIG_NAMES:
            files[path.name] = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
        else:
            undigestible.append(path.name)
    return files, undigestible


def main(argv: list[str]) -> int:
    stale = []
    undigested = []
    for pack in sorted(p for p in (ROOT / "rules").iterdir() if p.is_dir()):
        text = json.dumps(build(pack), indent=2) + "\n"
        target = pack / "manifest.json"
        if "--check" in argv:
            if not target.is_file() or target.read_text() != text:
                stale.append(pack.name)
        else:
            target.write_text(text)
    for check_dir in sorted(p for p in (ROOT / "engine" / "checks").iterdir() if p.is_dir()):
        record = check_dir / "check.json"
        if not record.is_file():
            continue
        files, undigestible = check_folder_digests(check_dir)
        if undigestible:
            undigested.append(f"{check_dir.name}: {', '.join(undigestible)}")
            continue
        doc = json.loads(record.read_text())
        if doc.get("rules", {}) != files:
            if "--check" in argv:
                stale.append(f"engine/checks/{check_dir.name}")
            else:
                doc["rules"] = files
                record.write_text(json.dumps(doc, indent=2) + "\n")
    if undigested:
        print("files in a check's rules directory that cannot be digested: " + "; ".join(undigested))
        return 1
    if stale:
        print("stale manifests: " + ", ".join(stale))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
