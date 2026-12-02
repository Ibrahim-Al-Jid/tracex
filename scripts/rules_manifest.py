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
    files = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(pack.glob("*.yml"))}
    rules = sorted(r["id"] for f in sorted(pack.glob("*.yml")) for r in (yaml.safe_load(f.read_text()) or {}).get("rules", []))
    return {"pack": pack.name, "version": old.get("version", "1"), "tool_id": old.get("tool_id", "semgrep"),
            "files": files, "rules": rules}


def main(argv: list[str]) -> int:
    stale = []
    for pack in sorted(p for p in (ROOT / "rules").iterdir() if p.is_dir()):
        text = json.dumps(build(pack), indent=2) + "\n"
        target = pack / "manifest.json"
        if "--check" in argv:
            if not target.is_file() or target.read_text() != text:
                stale.append(pack.name)
        else:
            target.write_text(text)
    if stale:
        print("stale manifests: " + ", ".join(stale))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
