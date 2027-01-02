"""Parse the CI workflow and the compose file before they reach CI, and syntax-check every `run:` block.

A step name with an unquoted ": " made a whole workflow invalid, so no job ran and nothing said why. This catches that class
of mistake locally and in the first CI step:

* every file must parse as YAML, and no mapping may repeat a key (PyYAML would silently keep the last one);
* every workflow `run:` block must pass `bash -n` (GitHub expressions `${{ ... }}` are replaced with a placeholder first).

    python scripts/lint_ci_files.py [file ...]      default: .github/workflows/*.yml and compose.yaml

Exit 0 when everything is clean, 1 otherwise. It needs PyYAML and bash; it runs nothing it checks.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]


class _UniqueKeys(yaml.SafeLoader):
    pass


def _mapping(loader: _UniqueKeys, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
    seen: set[Any] = set()
    for key_node, _ in node.value:
        if key_node.tag == "tag:yaml.org,2002:merge":
            continue
        key = loader.construct_object(key_node, deep=True)
        if key in seen:
            raise yaml.constructor.ConstructorError(None, None, f"duplicate key {key!r}", key_node.start_mark)
        seen.add(key)
    return loader.construct_mapping(node, deep)


_UniqueKeys.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping)


def run_blocks(doc: Any) -> list[tuple[str, str]]:
    """(where, script) for every step `run:` in a workflow document."""
    out: list[tuple[str, str]] = []
    jobs = doc.get("jobs") if isinstance(doc, dict) else None
    for job, body in (jobs or {}).items():
        for i, step in enumerate((body or {}).get("steps") or []):
            if isinstance(step, dict) and isinstance(step.get("run"), str):
                out.append((f"jobs.{job}.steps[{i}] {step.get('name', '')}".strip(), step["run"]))
    return out


def check(path: Path) -> list[str]:
    problems: list[str] = []
    try:
        doc = yaml.load(path.read_text(encoding="utf-8"), Loader=_UniqueKeys)
    except yaml.YAMLError as exc:
        return [f"{path}: {str(exc).splitlines()[0]} {getattr(exc, 'problem_mark', '') or ''}".strip()]
    if ".github" in path.parts:
        for where, script in run_blocks(doc):
            cleaned = re.sub(r"\$\{\{.*?\}\}", "X", script)
            r = subprocess.run(["bash", "-n"], input=cleaned.encode("utf-8"), capture_output=True, check=False)
            if r.returncode != 0:
                reason = r.stderr.decode("utf-8", errors="replace").strip().splitlines()
                problems.append(f"{path}: {where}: {reason[0] if reason else 'bash -n failed'}")
    return problems


def main(argv: list[str]) -> int:
    files = [Path(a) for a in argv] or sorted((ROOT / ".github" / "workflows").glob("*.y*ml")) + [ROOT / "compose.yaml"]
    problems = [p for f in files for p in check(f)]
    for p in problems:
        print(f"FAIL {p}")
    if not problems:
        print(f"ok: {len(files)} file(s) parse and every run block passes bash -n")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
