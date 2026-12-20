"""Fail when `.env.example` and the settings class disagree.

`.env.example` opens by saying every setting the code reads appears in it, and six did not: `analyzer_parallelism`,
`tool_cache_enabled` and the four `e2e_*` switches the real-model journey needs. An operator reading the example file
could not discover the two worker settings at all, and the file's own first line was false. This is the check that keeps
it true in both directions: every field of `Settings` has a name in the file, and every name in the file is a field.

A name is `TRACEX_` plus the field name in capitals, which is what `SettingsConfigDict(env_prefix="TRACEX_")` reads. A
commented-out line counts as present: the file names the settings a deployment may set and comments out the ones whose
default is the answer, and a name a reader can find is a name they can set.

    python scripts/check_env_example.py [--root PATH]

Exit 0 when the two agree, 1 when they do not, naming each difference. Standard library only: the settings module is read
as text through `ast`, so the check needs nothing installed and reads nothing it is not comparing.
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

SETTINGS = Path("backend/src/tracex/core/settings.py")
EXAMPLE = Path(".env.example")
# Names the example file carries that are not `Settings` fields, each with the reader that does read them. The
# maintenance interval is the compose service's own loop (`compose.yaml:72`), not a setting the application loads, so it
# belongs in the file an operator fills in without belonging to the class.
NOT_SETTINGS = {
    "TRACEX_MAINTENANCE_INTERVAL_SECONDS": "read by the maintenance compose service's loop (compose.yaml:72)",
}
NAME = re.compile(r"^\s*#?\s*(TRACEX_[A-Z0-9_]+)\s*=")


def field_names(source: str) -> set[str]:
    """The `Settings` fields, as the environment names the class reads them from."""
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "Settings":
            return {
                "TRACEX_" + target.target.id.upper()
                for target in node.body
                if isinstance(target, ast.AnnAssign) and isinstance(target.target, ast.Name)
            }
    raise SystemExit(f"{SETTINGS}: no class Settings found")


def example_names(text: str) -> set[str]:
    return {m.group(1) for m in (NAME.match(line) for line in text.splitlines()) if m}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=".", help="repository root (default: the working directory)")
    args = parser.parse_args(argv)
    root = Path(args.root)
    fields = field_names((root / SETTINGS).read_text())
    names = example_names((root / EXAMPLE).read_text())
    missing = sorted(fields - names)
    extra = sorted(names - fields - set(NOT_SETTINGS))
    for name in missing:
        print(f"missing from {EXAMPLE}: {name}")
    for name in extra:
        print(f"not a setting in {SETTINGS}: {name}")
    if missing or extra:
        print(f"FAIL: {len(missing)} missing, {len(extra)} not a setting "
              f"({len(fields)} field(s), {len(names)} name(s))")
        return 1
    print(f"ok: {len(fields)} setting(s), each named once in {EXAMPLE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
