"""Write the ``rules`` map inside each check's ``check.json``: the digest of every rule and config file it owns.

    python scripts/rules_manifest.py          # regenerate every check record's rules map
    python scripts/rules_manifest.py --check  # fail when a record's rules map is out of date

The registry refuses a check folder whose files do not match its record, so a rule or config change is always a
visible, reviewed record change too. This used to write a manifest per rule pack as well; the packs are gone with the
compatibility layout, and a check folder is the only place rules live now.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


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
    for check_dir in sorted(p for p in (ROOT / "catalog" / "checks").iterdir() if p.is_dir()):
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
                stale.append(f"catalog/checks/{check_dir.name}")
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
